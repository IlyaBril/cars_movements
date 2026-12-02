import os
import tempfile
import imageio_ffmpeg
import logging
import pandas as pd
import plotly.graph_objects as go
import subprocess

from datetime import datetime, timedelta, date
from typing import List, Optional
from PIL import Image

from app.services.data_service import DataService
from app.services.sankey_service import create_snapshot_figure, get_link_colors, prepare_sankey_data, SankeyService


logger = logging.getLogger(__name__)

class GifService:
    """Сервис для создания GIF-отчетов динамики движения"""
    
    def __init__(self):
        self.data_service = DataService()

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        self.data_service.__exit__(exc_type, exc_val, exc_tb)
    
    def get_hourly_snapshots_optimized(
        self, 
        date: str, 
        zone_type: str = "main",
        interval_minutes: int = 30,
        filters: dict | None = None,
    ) -> tuple:
        """Получение снимков с однократной загрузкой данных"""

        target_date = pd.Timestamp(date).date()
        
        # Загрузка данных
        with self.data_service:
            df = self.data_service.get_data(date, filters=filters)
            zone_to_group, allowed_zones = self.data_service._prepare_zones_and_mapping(zone_type, df)
            df_transformed = self.data_service._transform_dataframe(df, zone_to_group)
        
        start_time = datetime.combine(
            target_date, datetime.min.time().replace(hour=6))
        end_time = datetime.combine(
            target_date, datetime.min.time().replace(hour=23, minute=59))
        
        snapshots = []
        current_time = start_time
        
        while current_time <= end_time:
            sankey_data = prepare_sankey_data(
                df_transformed,
                target_date,
                allowed_zones,
                current_time,
            )
            
            total_flow = sum(
                link['value'] for link in sankey_data.get('links', [])
                )
            
            snapshots.append({
                'time': current_time.strftime("%H:%M"),
                'sankey_data': sankey_data,
                'total_flow': total_flow,
                'nodes_count': len(sankey_data.get('nodes', []))
            })
            
            current_time += timedelta(minutes=interval_minutes)
        
        return snapshots, allowed_zones
    
    def create_gif_report(
        self,
        date: str,
        zone_type: str = "main",
        interval_minutes: int = 30,
        output_path: Optional[str] = None,
        duration: float = 1.0,
        max_frames: int = 24,
        convert_to_mp4: bool = True,          # <-- новый флаг
        crf: int = 23,                        # качество H.264
        filters: dict | None = None,
    ) -> Optional[str]:
        """
        Создаёт отчёт динамики движения.

        Если convert_to_mp4=True — сначала собирает GIF, затем конвертирует
        его в MP4 и возвращает путь к MP4. Иначе — путь к GIF.
        """

        snapshots, allowed_zones = self.get_hourly_snapshots_optimized(
            date, zone_type, interval_minutes, filters=filters
        )

        if not snapshots:
            logger.warning("Нет данных для создания отчёта")
            return None

        valid_snapshots = [
            s for s in snapshots if s['sankey_data'].get('node_labels')
        ]
        if not valid_snapshots:
            logger.warning("Нет снимков с данными")
            return None

        if len(valid_snapshots) > max_frames:
            step = max(1, len(valid_snapshots) // max_frames)
            valid_snapshots = valid_snapshots[::step]

        with tempfile.TemporaryDirectory() as temp_dir:
            frame_paths = []

            for i, snapshot in enumerate(valid_snapshots):
                fig = create_snapshot_figure(
                    snapshot, date, zone_type, allowed_zones,
                    i, len(valid_snapshots),
                )
                frame_path = os.path.join(temp_dir, f"frame_{i:03d}.png")
                fig.write_image(frame_path, width=1200, height=800, scale=1.2)
                frame_paths.append(frame_path)

            if not frame_paths:
                return None

            # ---- 1. Собираем GIF во временный файл ----
            gif_path = os.path.join(temp_dir, "report.gif")

            images = []
            for frame_path in frame_paths:
                img = Image.open(frame_path)
                if img.mode == 'RGBA':
                    img = img.convert('RGB')
                images.append(img)

            images[0].save(
                gif_path,
                save_all=True,
                append_images=images[1:],
                duration=duration * 1000,
                loop=0,
                optimize=True,
                quality=85,
            )
            logger.info(f"GIF собран: {gif_path}, кадров: {len(images)}")

            # ---- 2. Если нужен MP4 — конвертируем ----
            if not convert_to_mp4:
                final_path = output_path or os.path.join(
                    tempfile.gettempdir(),
                    f"sankey_dynamics_{date}_{zone_type}.gif",
                )
                # копируем из temp_dir, т.к. он сейчас удалится
                import shutil
                shutil.copy2(gif_path, final_path)
                return final_path

            if output_path is None:
                output_path = os.path.join(
                    tempfile.gettempdir(),
                    f"sankey_dynamics_{date}_{zone_type}.mp4",
                )

            self._convert_gif_to_mp4(gif_path, output_path, crf=crf)
            logger.info(f"MP4 создан: {output_path}")
            return output_path

    def _convert_gif_to_mp4(
        self,
        gif_path: str,
        mp4_path: str,
        crf: int = 23,
    ) -> None:
        """
        Конвертирует GIF в H.264 MP4.

        - pixel format yuv420p       — совместимость с браузерами/QuickTime
        - scale=trunc(iw/2)*2:...    — H.264 требует чётные размеры
        - +faststart                 — быстрый старт воспроизведения в вебе
        - fps из GIF                 — берётся автоматически из файла
        """
        if not os.path.exists(gif_path):
            raise FileNotFoundError(f"GIF не найден: {gif_path}")

        ffmpeg_exe = imageio_ffmpeg.get_ffmpeg_exe()

        cmd = [
            ffmpeg_exe,
            "-y",                          # перезаписать файл
            "-i", gif_path,
            "-movflags", "+faststart",
            "-pix_fmt", "yuv420p",
            "-vf", "scale=trunc(iw/2)*2:trunc(ih/2)*2",
            "-c:v", "libx264",
            "-crf", str(crf),
            "-preset", "medium",
            mp4_path,
        ]

        logger.debug(f"FFmpeg cmd: {' '.join(cmd)}")

        result = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
        )

        if result.returncode != 0:
            logger.error(f"FFmpeg stderr:\n{result.stderr}")
            raise RuntimeError(
                f"FFmpeg завершился с кодом {result.returncode}"
            )

        if not os.path.exists(mp4_path):
            raise RuntimeError("FFmpeg не создал MP4-файл")

