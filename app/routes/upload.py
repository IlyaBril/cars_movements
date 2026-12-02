import base64
import logging
import zipfile
from fastapi import APIRouter, UploadFile, File, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, StreamingResponse, Response
from fastapi.templating import Jinja2Templates
from io import BytesIO
from pathlib import Path

from app.services.data_service import DataService


router = APIRouter(prefix="/upload", tags=["upload"])
templates = Jinja2Templates(directory="templates")

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

MAX_FILE_SIZE = 10 * 1024 * 1024
ALLOWED_EXTENSIONS = ('.xlsx', '.xls')


async def get_validated_excel(file: UploadFile) -> tuple[str, bytes]:
    """Проверяет и читает загруженный Excel-файл.
    Возвращает (расширение, содержимое). Бросает HTTPException при ошибке."""
    ext = Path(file.filename or '').suffix.lower()
    if ext not in ALLOWED_EXTENSIONS:
        raise HTTPException(status_code=400, detail="Поддерживаются только .xlsx и .xls файлы")

    file_content = await file.read(MAX_FILE_SIZE + 1)
    if len(file_content) > MAX_FILE_SIZE:
        raise HTTPException(status_code=413, detail="Файл слишком большой")

    is_xlsx = zipfile.is_zipfile(BytesIO(file_content))
    is_xls = file_content[:4] == b'\xd0\xcf\x11\xe0'
    if not (is_xlsx or is_xls):
        raise HTTPException(status_code=400, detail="Файл не является корректным Excel")

    return ext, file_content


@router.get('/', response_class=HTMLResponse)
def upload_page(request: Request):
    """Страница загрузки"""
    return templates.TemplateResponse(
        request=request,
        name="upload.html",
        context={
            "request": request,
        }
    )


@router.post('/')
async def upload_excel(file: UploadFile = File(...)):
    try:
        ext, file_content = await get_validated_excel(file)

        service = DataService()
        with service:
            success, message, added_count = service.load_from_excel(file_content)

        if not success:
            status_code = 400 if "валидации" in message.lower() else 500
            raise HTTPException(status_code=status_code, detail=message)

        return JSONResponse({'success': success, 'message': message, 'added_count': added_count})

    except HTTPException:
        raise
    except Exception:
        raise HTTPException(status_code=500, detail='Ошибка обработки файла')

  
@router.post("/clear")
async def clear_database():
    """Очистка базы данных"""
    try:
        service = DataService()
        with service:
            success, message = service.clear_database()
        
        return JSONResponse({
            'success': success,
            'message': message
        })
        
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=f'Ошибка: {str(e)}')


@router.get("/export/")
async def export_excel():
    try:
        service = DataService()
        with service:
            excel_data = service.export_to_excel()
        
        if excel_data is None:
            raise HTTPException(status_code=404, detail='Нет данных для экспорта')
        
        # Просто возвращаем Response с байтами
        return Response(
            content=excel_data,
            media_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
            headers={'Content-Disposition': 'attachment; filename="export_database.xlsx"'}
        )
        
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f'{__name__} export error: {e}')
        raise HTTPException(status_code=500, detail=f'Ошибка экспорта: {str(e)}')
        
