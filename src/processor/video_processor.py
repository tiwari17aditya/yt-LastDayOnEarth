"""FFmpeg wrapper for composite video processing and standardized naming."""

import re
import subprocess
import tempfile
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional
from src.logging_config import get_logger
from src.exceptions import VideoProcessingError

logger = get_logger(component="VideoProcessor")


class VideoProcessor:
    """Orchestrates FFmpeg processing, filters, subtitles, and export."""

    def __init__(self, output_dir: Path = Path("output")) -> None:
        self.output_dir = output_dir
        self.output_dir.mkdir(parents=True, exist_ok=True)

    def generate_output_filename(self, original_filename: str) -> str:
        """Formulate filename: <Title>_Processed_<DDMMYYYY>.mp4"""
        stem = Path(original_filename).stem
        # Clean special chars and spaces
        clean_stem = re.sub(r"[^\w\s-]", "", stem).strip().replace(" ", "_")
        today_date = datetime.now().strftime("%d%m%Y")
        return f"{clean_stem}_Processed_{today_date}.mp4"

    def get_output_path(self, original_filename: str) -> Path:
        base_filename = self.generate_output_filename(original_filename)
        candidate = self.output_dir / base_filename
        if not candidate.exists():
            return candidate

        stem = Path(base_filename).stem
        suffix = Path(base_filename).suffix
        counter = 1
        while candidate.exists():
            candidate = self.output_dir / f"{stem}_{counter}{suffix}"
            counter += 1
        logger.info(f"Resolved duplicate output name collision: {candidate.name}")
        return candidate

    def get_video_duration(self, video_path: Path) -> float:
        """Determines the duration of the video in seconds using ffprobe."""
        cmd = [
            "ffprobe",
            "-v", "error",
            "-show_entries", "format=duration",
            "-of", "default=noprint_wrappers=1:nokey=1",
            str(video_path),
        ]
        try:
            res = subprocess.run(cmd, capture_output=True, text=True, check=True, timeout=30)
            return float(res.stdout.strip())
        except Exception as e:
            logger.warning("Could not probe video duration, defaulting to 180.0s", extra_data={"error": str(e)})
            return 180.0

    def build_ffmpeg_command(
        self,
        input_video: Path,
        output_video: Path,
        subtitle_file: Optional[Path] = None,
        music_file: Optional[Path] = None,
        privacy_filter: Optional[str] = None,
        ducking_db: str = "-8dB",
        preset: str = "veryfast",
        outro_video: Optional[Path] = None,
        fade_duration: float = 0.7,
        mute_raw_audio: bool = False,
        like_prompt_png: Optional[Path] = None,
        like_prompt_enable: Optional[str] = None,
        start_time: Optional[float] = None,
        duration: Optional[float] = None,
    ) -> List[str]:
        """Assembles robust FFmpeg command for composite rendering in a single pass."""
        cmd = ["ffmpeg", "-y", "-nostdin"]
        if start_time is not None and start_time > 0:
            cmd.extend(["-ss", f"{start_time:.2f}"])
        if duration is not None and duration > 0:
            cmd.extend(["-t", f"{duration:.2f}"])
        cmd.extend(["-i", str(input_video)])

        next_idx = 1
        has_music = music_file is not None and Path(music_file).exists()
        if has_music:
            cmd.extend(["-i", str(music_file)])
            music_idx = next_idx
            next_idx += 1
        else:
            music_idx = -1

        has_outro = outro_video is not None and Path(outro_video).exists()
        if has_outro:
            cmd.extend(["-i", str(outro_video)])
            outro_idx = next_idx
            next_idx += 1
        else:
            outro_idx = -1

        has_like_prompt = (
            like_prompt_png is not None
            and Path(like_prompt_png).exists()
            and bool(like_prompt_enable)
            and like_prompt_enable != "0"
        )
        if has_like_prompt:
            cmd.extend(["-i", str(like_prompt_png)])
            like_idx = next_idx
            next_idx += 1
        else:
            like_idx = -1

        video_filters = []
        if privacy_filter:
            video_filters.append(privacy_filter)

        # Standardize canvas resolution to 1920x1080 60fps first so subtitles burn onto a clean canvas
        video_filters.append(
            "scale=1920:1080:force_original_aspect_ratio=decrease,pad=1920:1080:(ow-iw)/2:(oh-ih)/2,setsar=1,fps=60"
        )

        if subtitle_file and Path(subtitle_file).exists():
            # Escape path for FFmpeg subtitles filter on Windows
            escaped_sub = str(subtitle_file).replace("\\", "/").replace(":", "\\:")
            video_filters.append(f"subtitles='{escaped_sub}'")

        if has_outro:
            main_dur = float(duration) if (duration is not None and duration > 0) else self.get_duration(input_video)
            fade_dur = min(fade_duration, max(0.2, main_dur / 2.0)) if main_dur > 0 else 0.7
            fade_start = max(0.0, main_dur - fade_dur) if main_dur > 0 else 0.0

            base_chain = f"[0:v]{','.join(video_filters)}"
            if has_like_prompt:
                main_v_expr = (
                    f"{base_chain}[vprelike];"
                    f"[vprelike][{like_idx}:v]overlay=0:0:enable='{like_prompt_enable}'"
                )
            else:
                main_v_expr = base_chain

            if main_dur > 0:
                v0_chain = f"{main_v_expr},fade=t=out:st={fade_start:.2f}:d={fade_dur:.2f}[v0];"
            else:
                v0_chain = f"{main_v_expr}[v0];"

            outro_v_filters = [
                "scale=1920:1080:force_original_aspect_ratio=decrease,pad=1920:1080:(ow-iw)/2:(oh-ih)/2,setsar=1,fps=60",
                f"fade=t=in:st=0:d={fade_dur:.2f}",
            ]

            if has_music:
                if mute_raw_audio:
                    # Clean isolated background soundtrack (zero mic noise / rogue audio leak from recording)
                    audio_chain = (
                        f"[{music_idx}:a]volume=0dB,aformat=sample_rates=44100:channel_layouts=stereo,afade=t=out:st={fade_start:.2f}:d={fade_dur:.2f}[a0];"
                    )
                else:
                    audio_chain = (
                        f"[{music_idx}:a]volume={ducking_db}[bg];"
                        f"[0:a][bg]amix=inputs=2:duration=first:dropout_transition=2,aformat=sample_rates=44100:channel_layouts=stereo,afade=t=out:st={fade_start:.2f}:d={fade_dur:.2f}[a0];"
                    )
            else:
                audio_chain = (
                    f"[0:a]aformat=sample_rates=44100:channel_layouts=stereo,afade=t=out:st={fade_start:.2f}:d={fade_dur:.2f}[a0];"
                )

            outro_a_chain = f"[{outro_idx}:a]aformat=sample_rates=44100:channel_layouts=stereo,afade=t=in:st=0:d={fade_dur:.2f}[a1];"
            concat_chain = "[v0][a0][v1][a1]concat=n=2:v=1:a=1[vout][aout]"

            filter_complex = (
                f"{v0_chain}"
                f"[{outro_idx}:v]{','.join(outro_v_filters)}[v1];"
                f"{audio_chain}{outro_a_chain}{concat_chain}"
            )
            cmd.extend([
                "-filter_complex", filter_complex,
                "-map", "[vout]",
                "-map", "[aout]",
            ])

        elif video_filters and (has_music or has_like_prompt):
            vf_string = ",".join(video_filters)
            if has_like_prompt:
                v_chain = (
                    f"[0:v]{vf_string}[vprelike];"
                    f"[vprelike][{like_idx}:v]overlay=0:0:enable='{like_prompt_enable}'[vout]"
                )
            else:
                v_chain = f"[0:v]{vf_string}[vout]"

            if has_music:
                if mute_raw_audio:
                    filter_complex = (
                        f"{v_chain};"
                        f"[{music_idx}:a]volume=0dB,aformat=sample_rates=44100:channel_layouts=stereo[aout]"
                    )
                else:
                    filter_complex = (
                        f"{v_chain};"
                        f"[{music_idx}:a]volume={ducking_db}[bg];"
                        f"[0:a][bg]amix=inputs=2:duration=first:dropout_transition=2[aout]"
                    )
                cmd.extend([
                    "-filter_complex", filter_complex,
                    "-map", "[vout]",
                    "-map", "[aout]",
                ])
            else:
                cmd.extend([
                    "-filter_complex", v_chain,
                    "-map", "[vout]",
                    "-map", "0:a?",
                ])
        elif video_filters:
            cmd.extend(["-vf", ",".join(video_filters)])
            cmd.extend(["-map", "0:v", "-map", "0:a?"])
        elif has_music:
            if mute_raw_audio:
                filter_complex = (
                    f"[{music_idx}:a]volume=0dB,aformat=sample_rates=44100:channel_layouts=stereo[aout]"
                )
            else:
                filter_complex = (
                    f"[{music_idx}:a]volume={ducking_db}[bg];"
                    f"[0:a][bg]amix=inputs=2:duration=first:dropout_transition=2[aout]"
                )
            cmd.extend([
                "-filter_complex", filter_complex,
                "-map", "0:v",
                "-map", "[aout]",
            ])

        cmd.extend([
            "-c:v", "libx264",
            "-preset", preset,
            "-crf", "20",
            "-c:a", "aac",
            "-b:a", "192k",
            "-movflags", "+faststart",
            str(output_video),
        ])

        return cmd

    def get_duration(self, video_path: Path) -> float:
        """Retrieves duration of a media file in seconds using ffprobe."""
        cmd = [
            "ffprobe", "-v", "error",
            "-show_entries", "format=duration",
            "-of", "default=noprint_wrappers=1:nokey=1",
            str(video_path),
        ]
        res = subprocess.run(cmd, capture_output=True, text=True, check=False)
        if res.returncode == 0 and res.stdout.strip():
            try:
                return float(res.stdout.strip())
            except ValueError:
                pass
        return 0.0

    def append_outro_tail(
        self,
        main_video: Path,
        outro_video: Path,
        output_video: Path,
        preset: str = "veryfast",
        fade_duration: float = 0.7,
    ) -> Path:
        """Seamlessly appends the animated outro tail with a smooth cinematic fade-out/fade-in dip to black."""
        if not outro_video.exists():
            logger.warning(f"Outro tail video not found at {outro_video}; skipping outro appending.")
            return main_video

        main_duration = self.get_duration(main_video)
        fade_dur = min(fade_duration, max(0.2, main_duration / 2.0)) if main_duration > 0 else 0.7
        fade_start = max(0.0, main_duration - fade_dur) if main_duration > 0 else 0.0

        if main_duration > 0:
            filter_complex = (
                f"[0:v]scale=1920:1080:force_original_aspect_ratio=decrease,pad=1920:1080:(ow-iw)/2:(oh-ih)/2,setsar=1,fps=60,fade=t=out:st={fade_start:.2f}:d={fade_dur:.2f}[v0];"
                f"[1:v]scale=1920:1080:force_original_aspect_ratio=decrease,pad=1920:1080:(ow-iw)/2:(oh-ih)/2,setsar=1,fps=60,fade=t=in:st=0:d={fade_dur:.2f}[v1];"
                f"[0:a]aformat=sample_rates=44100:channel_layouts=stereo,afade=t=out:st={fade_start:.2f}:d={fade_dur:.2f}[a0];"
                f"[1:a]aformat=sample_rates=44100:channel_layouts=stereo,afade=t=in:st=0:d={fade_dur:.2f}[a1];"
                f"[v0][a0][v1][a1]concat=n=2:v=1:a=1[v][a]"
            )
        else:
            filter_complex = (
                "[0:v]scale=1920:1080:force_original_aspect_ratio=decrease,pad=1920:1080:(ow-iw)/2:(oh-ih)/2,setsar=1,fps=60[v0];"
                "[1:v]scale=1920:1080:force_original_aspect_ratio=decrease,pad=1920:1080:(ow-iw)/2:(oh-ih)/2,setsar=1,fps=60[v1];"
                "[0:a]aformat=sample_rates=44100:channel_layouts=stereo[a0];"
                "[1:a]aformat=sample_rates=44100:channel_layouts=stereo[a1];"
                "[v0][a0][v1][a1]concat=n=2:v=1:a=1[v][a]"
            )

        cmd = [
            "ffmpeg", "-y", "-nostdin",
            "-i", str(main_video),
            "-i", str(outro_video),
            "-filter_complex", filter_complex,
            "-map", "[v]",
            "-map", "[a]",
            "-c:v", "libx264",
            "-preset", preset,
            "-crf", "20",
            "-c:a", "aac",
            "-b:a", "192k",
            "-movflags", "+faststart",
            str(output_video),
        ]

        logger.info(f"Appending animated outro tail ({outro_video.name}) to final video: {output_video.name}")
        res = subprocess.run(cmd, capture_output=True, text=True, check=False, stdin=subprocess.DEVNULL)
        if res.returncode != 0:
            raise VideoProcessingError(
                operation="append_outro_tail",
                root_cause=f"FFmpeg concat failed: {res.stderr[-400:]}",
                recovery_action="Check FFmpeg filters and input stream codecs.",
                file_path=str(output_video),
            )

        return output_video

    def _probe_stream_profile(self, video_path: Path) -> Dict[str, Any]:
        """Inspect video/audio stream codec & dimensions plus first keyframe after 5s."""
        import json as _json

        info: Dict[str, Any] = {}
        try:
            res = subprocess.run(
                [
                    "ffprobe",
                    "-v",
                    "error",
                    "-show_entries",
                    "stream=codec_type,codec_name,width,height,r_frame_rate,pix_fmt,sample_rate,channels",
                    "-show_entries",
                    "format=duration",
                    "-of",
                    "json",
                    str(video_path),
                ],
                capture_output=True,
                text=True,
                check=False,
                timeout=20,
            )
            if res.returncode == 0 and res.stdout.strip():
                data = _json.loads(res.stdout)
                info["duration"] = float((data.get("format") or {}).get("duration") or 0.0)
                for st in data.get("streams") or []:
                    if st.get("codec_type") == "video" and "video" not in info:
                        info["video"] = st
                    elif st.get("codec_type") == "audio" and "audio" not in info:
                        info["audio"] = st
        except Exception as exc:
            logger.debug(f"Stream profile probe skipped for {video_path.name}: {exc}")
        return info

    def _find_keyframe_after(self, video_path: Path, min_seconds: float = 5.0, max_scan: float = 20.0) -> Optional[float]:
        """Find exact PTS timestamp of the first IDR/keyframe >= min_seconds for lossless splice."""
        try:
            res = subprocess.run(
                [
                    "ffprobe",
                    "-v",
                    "error",
                    "-skip_frame",
                    "nokey",
                    "-select_streams",
                    "v:0",
                    "-read_intervals",
                    f"0%+{max_scan:.1f}",
                    "-show_entries",
                    "frame=pts_time,best_effort_timestamp_time",
                    "-of",
                    "csv=p=0",
                    str(video_path),
                ],
                capture_output=True,
                text=True,
                check=False,
                timeout=25,
            )
            if res.returncode != 0:
                return None
            for line in res.stdout.splitlines():
                for token in line.split(","):
                    token = token.strip()
                    if not token or token == "N/A":
                        continue
                    try:
                        pts = float(token)
                        if pts >= min_seconds:
                            return pts
                    except ValueError:
                        continue
        except Exception as exc:
            logger.debug(f"Keyframe probe failed for {video_path.name}: {exc}")
        return None

    def _apply_bumper_splice_fast(
        self,
        main_video: Path,
        output_video: Path,
        bg_path: Path,
        vf_bumper: str,
        duration: float,
        audio_file: Optional[Path],
        preset: str,
    ) -> Optional[Path]:
        """Prepend intro bumper by re-encoding only [0..cut_ts] and stream-copying the tail."""
        profile = self._probe_stream_profile(main_video)
        total_dur = float(profile.get("duration") or 0.0)
        v_st = profile.get("video") or {}
        a_st = profile.get("audio") or {}
        if (
            total_dur <= 30.0
            or v_st.get("codec_name") != "h264"
            or v_st.get("width") != 1920
            or v_st.get("height") != 1080
            or a_st.get("codec_name") != "aac"
        ):
            return None

        cut_ts = self._find_keyframe_after(main_video, min_seconds=max(5.0, duration + 1.5))
        if cut_ts is None or cut_ts >= total_dur - 1.0:
            return None

        target_pix_fmt = str(v_st.get("pix_fmt") or "yuv420p")
        fade_offset = max(1.0, duration - 0.5)
        with tempfile.TemporaryDirectory() as tmp_dir:
            tmp_path = Path(tmp_dir)
            head_ts = tmp_path / "head_bumper.ts"
            tail_ts = tmp_path / "tail_copy.ts"
            concat_txt = tmp_path / "concat.txt"

            if audio_file and Path(audio_file).exists():
                delay_ms = int(fade_offset * 1000)
                fc = (
                    f"[0:v]loop=loop=210:size=1:start=0,{vf_bumper},format={target_pix_fmt},settb=AVTB,setpts=PTS-STARTPTS[vbumper];"
                    f"[1:v]trim=start=0:end={cut_ts:.6f},fps=60,scale=1920:1080:force_original_aspect_ratio=decrease,"
                    f"pad=1920:1080:(ow-iw)/2:(oh-ih)/2,setsar=1,format={target_pix_fmt},settb=AVTB,setpts=PTS-STARTPTS[vgame];"
                    f"[vbumper][vgame]xfade=transition=fade:duration=0.5:offset={fade_offset:.2f},format={target_pix_fmt}[vout];"
                    f"[1:a]atrim=start=0:end={cut_ts:.6f},asetpts=PTS-STARTPTS,adelay={delay_ms}|{delay_ms},volume=-4dB[agame_delayed];"
                    f"[2:a]adelay=300|300,volume=1.0[avoice];"
                    f"[agame_delayed][avoice]amix=inputs=2:duration=first:dropout_transition=2,"
                    f"aformat=sample_rates=44100:channel_layouts=stereo[aout]"
                )
                head_cmd = [
                    "ffmpeg", "-y", "-nostdin",
                    "-loop", "1", "-t", f"{duration:.2f}", "-i", str(bg_path),
                    "-i", str(main_video),
                    "-i", str(audio_file),
                    "-filter_complex", fc,
                    "-map", "[vout]", "-map", "[aout]",
                    "-c:v", "libx264", "-preset", preset, "-crf", "20", "-pix_fmt", target_pix_fmt,
                    "-c:a", "aac", "-b:a", "192k",
                    "-bsf:v", "h264_mp4toannexb", "-f", "mpegts",
                    str(head_ts),
                ]
            else:
                fc = (
                    f"[0:v]loop=loop=210:size=1:start=0,{vf_bumper},format={target_pix_fmt},settb=AVTB,setpts=PTS-STARTPTS[vbumper];"
                    f"[1:v]trim=start=0:end={cut_ts:.6f},fps=60,scale=1920:1080:force_original_aspect_ratio=decrease,"
                    f"pad=1920:1080:(ow-iw)/2:(oh-ih)/2,setsar=1,format={target_pix_fmt},settb=AVTB,setpts=PTS-STARTPTS[vgame];"
                    f"[vbumper][vgame]xfade=transition=fade:duration=0.5:offset={fade_offset:.2f},format={target_pix_fmt}[vout];"
                    f"[1:a]atrim=start=0:end={cut_ts:.6f},asetpts=PTS-STARTPTS,"
                    f"adelay={int(fade_offset * 1000)}|{int(fade_offset * 1000)},"
                    f"aformat=sample_rates=44100:channel_layouts=stereo[aout]"
                )
                head_cmd = [
                    "ffmpeg", "-y", "-nostdin",
                    "-loop", "1", "-t", f"{duration:.2f}", "-i", str(bg_path),
                    "-i", str(main_video),
                    "-filter_complex", fc,
                    "-map", "[vout]", "-map", "[aout]",
                    "-c:v", "libx264", "-preset", preset, "-crf", "20", "-pix_fmt", target_pix_fmt,
                    "-c:a", "aac", "-b:a", "192k",
                    "-bsf:v", "h264_mp4toannexb", "-f", "mpegts",
                    str(head_ts),
                ]

            head_res = subprocess.run(head_cmd, capture_output=True, text=True, check=False, stdin=subprocess.DEVNULL)
            if head_res.returncode != 0 or not head_ts.exists():
                logger.warning(
                    "Fast bumper head splice failed; falling back to full intro encode",
                    extra_data={
                        "operation": "apply_bumper_splice_fast.head",
                        "component": "VideoProcessor",
                        "file": str(main_video),
                        "root_cause": (head_res.stderr or "")[-250:],
                        "recovery_action": "fallback to full xfade encode",
                        "status": "degraded",
                    },
                )
                return None

            tail_cmd = [
                "ffmpeg", "-y", "-nostdin",
                "-ss", f"{cut_ts:.6f}",
                "-i", str(main_video),
                "-c", "copy",
                "-bsf:v", "h264_mp4toannexb",
                "-f", "mpegts",
                str(tail_ts),
            ]
            tail_res = subprocess.run(tail_cmd, capture_output=True, text=True, check=False, stdin=subprocess.DEVNULL)
            if tail_res.returncode != 0 or not tail_ts.exists():
                return None

            concat_txt.write_text(
                f"file '{head_ts.resolve().as_posix()}'\nfile '{tail_ts.resolve().as_posix()}'\n",
                encoding="utf-8",
            )
            concat_cmd = [
                "ffmpeg", "-y", "-nostdin",
                "-f", "concat", "-safe", "0",
                "-i", str(concat_txt),
                "-c", "copy",
                "-bsf:a", "aac_adtstoasc",
                "-movflags", "+faststart",
                str(output_video),
            ]
            concat_res = subprocess.run(concat_cmd, capture_output=True, text=True, check=False, stdin=subprocess.DEVNULL)
            if concat_res.returncode == 0 and output_video.exists() and output_video.stat().st_size > 0:
                logger.info(
                    f"Applied keyframe-aligned fast splice bumper at t={cut_ts:.2f}s -> {output_video.name}"
                )
                return output_video
        return None

    def apply_intro(
        self,
        main_video: Path,
        output_video: Path,
        intro_style: str = "bumper",
        intro_audio: Optional[Path] = None,
        intro_bg_image: Optional[Path] = None,
        episode_number: Optional[int] = None,
        episode_title: Optional[str] = None,
        player_name: str = "adistar656",
        player_id: str = "#9045",
        clan_name: str = "Stark029",
        duration: float = 3.5,
        preset: str = "veryfast",
        intro_audio_enabled: bool = False,
        intro_audio_language: str = "en",
        use_prebuilt_bumper_image: bool = False,
        fast_splice: bool = True,
    ) -> Path:
        """Applies either a Cinematic Intro Bumper (Option A) or an In-Game HUD Overlay (Option B)."""
        from src.processor.intro_generator import IntroGenerator

        style = (intro_style or "none").lower()
        if style == "none":
            return main_video

        generator = IntroGenerator(
            player_name=player_name,
            player_id=player_id,
            clan_name=clan_name,
            intro_style=style,
            intro_duration=duration,
            bg_image_path=intro_bg_image,
        )

        audio_file = intro_audio
        if audio_file and not Path(audio_file).exists():
            audio_file = None

        if not audio_file and intro_audio_enabled:
            audio_file = generator.get_prebaked_intro_audio(language=intro_audio_language)
        elif not intro_audio_enabled:
            audio_file = None

        output_video.parent.mkdir(parents=True, exist_ok=True)

        if style == "bumper":
            bg_path = intro_bg_image if (intro_bg_image and Path(intro_bg_image).exists()) else Path("assets/backgrounds/ldoe_cover_art.jpg")
            if not bg_path.exists():
                logger.warning(f"Intro cover art background not found at {bg_path}; falling back to raw video.")
                return main_video

            if use_prebuilt_bumper_image:
                vf_bumper = "scale=1920:1080:force_original_aspect_ratio=increase,crop=1920:1080,fps=60"
            else:
                bumper_filters = generator.build_bumper_filters(
                    episode_num=episode_number,
                    episode_title=episode_title,
                )
                vf_bumper = ",".join(bumper_filters)

            if fast_splice and main_video.exists() and main_video.stat().st_size >= 1024 * 1024:
                spliced = self._apply_bumper_splice_fast(
                    main_video=main_video,
                    output_video=output_video,
                    bg_path=bg_path,
                    vf_bumper=vf_bumper,
                    duration=duration,
                    audio_file=audio_file,
                    preset=preset,
                )
                if spliced is not None:
                    return spliced

            fade_offset = max(1.0, duration - 0.5)

            if audio_file and Path(audio_file).exists():
                delay_ms = int(fade_offset * 1000)
                filter_complex = (
                    f"[0:v]loop=loop=210:size=1:start=0,{vf_bumper},settb=AVTB,setpts=PTS-STARTPTS[vbumper];"
                    f"[1:v]fps=60,scale=1920:1080:force_original_aspect_ratio=decrease,pad=1920:1080:(ow-iw)/2:(oh-ih)/2,setsar=1,settb=AVTB,setpts=PTS-STARTPTS[vgame];"
                    f"[vbumper][vgame]xfade=transition=fade:duration=0.5:offset={fade_offset:.2f}[vout];"
                    f"[1:a]adelay={delay_ms}|{delay_ms},volume=-4dB[agame_delayed];"
                    f"[2:a]adelay=300|300,volume=1.0[avoice];"
                    f"[agame_delayed][avoice]amix=inputs=2:duration=first:dropout_transition=2,aformat=sample_rates=44100:channel_layouts=stereo[aout]"
                )
                cmd = [
                    "ffmpeg", "-y", "-nostdin",
                    "-loop", "1", "-t", f"{duration:.2f}", "-i", str(bg_path),
                    "-i", str(main_video),
                    "-i", str(audio_file),
                    "-filter_complex", filter_complex,
                    "-map", "[vout]", "-map", "[aout]",
                    "-c:v", "libx264", "-preset", preset, "-crf", "20",
                    "-c:a", "aac", "-b:a", "192k",
                    "-movflags", "+faststart",
                    str(output_video)
                ]
            else:
                filter_complex = (
                    f"[0:v]loop=loop=210:size=1:start=0,{vf_bumper},settb=AVTB,setpts=PTS-STARTPTS[vbumper];"
                    f"[1:v]fps=60,scale=1920:1080:force_original_aspect_ratio=decrease,pad=1920:1080:(ow-iw)/2:(oh-ih)/2,setsar=1,settb=AVTB,setpts=PTS-STARTPTS[vgame];"
                    f"[vbumper][vgame]xfade=transition=fade:duration=0.5:offset={fade_offset:.2f}[vout];"
                    f"[1:a]adelay={int(fade_offset*1000)}|{int(fade_offset*1000)},aformat=sample_rates=44100:channel_layouts=stereo[aout]"
                )
                cmd = [
                    "ffmpeg", "-y", "-nostdin",
                    "-loop", "1", "-t", f"{duration:.2f}", "-i", str(bg_path),
                    "-i", str(main_video),
                    "-filter_complex", filter_complex,
                    "-map", "[vout]", "-map", "[aout]",
                    "-c:v", "libx264", "-preset", preset, "-crf", "20",
                    "-c:a", "aac", "-b:a", "192k",
                    "-movflags", "+faststart",
                    str(output_video)
                ]

        elif style == "overlay":
            hud_filters = generator.build_overlay_filters(episode_num=episode_number)
            vf_hud = ",".join(hud_filters)

            if audio_file and Path(audio_file).exists():
                filter_complex = (
                    f"{vf_hud}[hud];"
                    f"[0:v]fps=60,scale=1920:1080:force_original_aspect_ratio=decrease,pad=1920:1080:(ow-iw)/2:(oh-ih)/2,setsar=1[vgame];"
                    f"[vgame][hud]overlay=0:0:enable='between(t,0,4.0)'[vout];"
                    f"[0:a]volume=-10dB[agame_ducked];"
                    f"[1:a]adelay=200|200,volume=1.0[avoice];"
                    f"[agame_ducked][avoice]amix=inputs=2:duration=first:dropout_transition=2,aformat=sample_rates=44100:channel_layouts=stereo[aout]"
                )
                cmd = [
                    "ffmpeg", "-y", "-nostdin",
                    "-i", str(main_video),
                    "-i", str(audio_file),
                    "-filter_complex", filter_complex,
                    "-map", "[vout]", "-map", "[aout]",
                    "-c:v", "libx264", "-preset", preset, "-crf", "20",
                    "-c:a", "aac", "-b:a", "192k",
                    "-movflags", "+faststart",
                    str(output_video)
                ]
            else:
                filter_complex = (
                    f"{vf_hud}[hud];"
                    f"[0:v]fps=60,scale=1920:1080:force_original_aspect_ratio=decrease,pad=1920:1080:(ow-iw)/2:(oh-ih)/2,setsar=1[vgame];"
                    f"[vgame][hud]overlay=0:0:enable='between(t,0,4.0)'[vout]"
                )
                cmd = [
                    "ffmpeg", "-y", "-nostdin",
                    "-i", str(main_video),
                    "-filter_complex", filter_complex,
                    "-map", "[vout]", "-map", "0:a?",
                    "-c:v", "libx264", "-preset", preset, "-crf", "20",
                    "-c:a", "copy",
                    "-movflags", "+faststart",
                    str(output_video)
                ]
        else:
            return main_video

        logger.info(f"Applying intro ({style}) to {output_video.name}")
        res = subprocess.run(cmd, capture_output=True, text=True, check=False, stdin=subprocess.DEVNULL)
        if res.returncode != 0:
            raise VideoProcessingError(
                operation="apply_intro",
                root_cause=f"FFmpeg intro rendering failed: {res.stderr[-400:]}",
                recovery_action="Check intro fonts, background image, and audio files.",
                file_path=str(output_video),
            )
        return output_video

    def render(
        self,
        input_video: Path,
        output_video: Path,
        subtitle_file: Optional[Path] = None,
        music_file: Optional[Path] = None,
        privacy_filter: Optional[str] = None,
        ducking_db: str = "-15dB",
        preset: str = "veryfast",
        outro_tail: Optional[Path] = None,
        mute_raw_audio: bool = False,
        like_prompt_png: Optional[Path] = None,
        like_prompt_enable: Optional[str] = None,
        start_time: Optional[float] = None,
        duration: Optional[float] = None,
    ) -> Path:
        """Executes FFmpeg composite render with high-efficiency single-pass pipeline."""
        has_outro = outro_tail is not None and Path(outro_tail).exists()
        outro_path = Path(outro_tail) if has_outro else None

        cmd = self.build_ffmpeg_command(
            input_video=input_video,
            output_video=output_video,
            subtitle_file=subtitle_file,
            music_file=music_file,
            privacy_filter=privacy_filter,
            ducking_db=ducking_db,
            preset=preset,
            outro_video=outro_path,
            mute_raw_audio=mute_raw_audio,
            like_prompt_png=like_prompt_png,
            like_prompt_enable=like_prompt_enable,
            start_time=start_time,
            duration=duration,
        )

        logger.info(
            "Executing single-pass FFmpeg composite render command",
            extra_data={"output": str(output_video), "has_outro": has_outro},
        )
        try:
            result = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                check=False,
                stdin=subprocess.DEVNULL,
            )
            if result.returncode != 0:
                # If single-pass with outro fails due to an unexpected stream mismatch, attempt fallback to staged append
                if has_outro:
                    logger.warning(
                        f"Single-pass outro render failed ({result.stderr[-200:]}). Falling back to staged two-pass append."
                    )
                    staged_target = output_video.parent / f"staged_composite_{output_video.name}"
                    fallback_cmd = self.build_ffmpeg_command(
                        input_video=input_video,
                        output_video=staged_target,
                        subtitle_file=subtitle_file,
                        music_file=music_file,
                        privacy_filter=privacy_filter,
                        ducking_db=ducking_db,
                        preset=preset,
                        outro_video=None,
                        mute_raw_audio=mute_raw_audio,
                        like_prompt_png=like_prompt_png,
                        like_prompt_enable=like_prompt_enable,
                        start_time=start_time,
                        duration=duration,
                    )
                    sub_res = subprocess.run(fallback_cmd, capture_output=True, text=True, check=False, stdin=subprocess.DEVNULL)
                    if sub_res.returncode == 0 and staged_target.exists():
                        try:
                            return self.append_outro_tail(staged_target, outro_path, output_video, preset=preset)
                        finally:
                            if staged_target.exists():
                                staged_target.unlink()

                raise VideoProcessingError(
                    operation="render",
                    root_cause=f"FFmpeg failed with exit code {result.returncode}: {result.stderr[-400:]}",
                    recovery_action="Check FFmpeg filters and input stream codecs.",
                    file_path=str(input_video),
                )
            if not output_video.exists() or output_video.stat().st_size == 0:
                raise VideoProcessingError(
                    operation="render",
                    root_cause="FFmpeg completed but output video file is missing or 0 bytes.",
                    recovery_action="Check disk space and FFmpeg encoder settings.",
                    file_path=str(output_video),
                )

            logger.info("FFmpeg video rendering completed successfully in single pass", extra_data={"output": str(output_video)})
            return output_video
        except Exception as e:
            if isinstance(e, VideoProcessingError):
                raise
            raise VideoProcessingError(
                operation="render",
                root_cause=str(e),
                recovery_action="Ensure FFmpeg binary is accessible in system PATH.",
                file_path=str(input_video),
            )
