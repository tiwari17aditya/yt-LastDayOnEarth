"""Unit tests for Non-Intrusive In-Video Like & Subscribe Reminder Toast."""

from PIL import Image
from src.processor.like_prompt import LikePromptGenerator
from src.processor.video_processor import VideoProcessor


def test_like_prompt_trigger_windows():
    assert LikePromptGenerator.compute_trigger_windows(10.0) == []

    short_wins = LikePromptGenerator.compute_trigger_windows(45.0, show_duration=4.0)
    assert len(short_wins) == 1
    assert short_wins[0][1] > short_wins[0][0]

    long_wins = LikePromptGenerator.compute_trigger_windows(600.0, show_duration=4.5)
    assert len(long_wins) == 2
    assert long_wins[0][0] >= 15.0
    assert long_wins[1][0] > long_wins[0][1]
    expr = LikePromptGenerator.build_ffmpeg_enable_expr(long_wins)
    assert "between(t," in expr
    assert "+" in expr


def test_create_like_toast_overlay_safe_corner(tmp_path):
    gen = LikePromptGenerator()
    out_png = tmp_path / "like_toast.png"
    res = gen.create_like_toast_overlay(out_png)
    assert res.exists()
    with Image.open(res) as img:
        assert img.size == (1920, 1080)
        assert img.mode == "RGBA"
        # Top half & right edge must be completely transparent
        assert img.getpixel((960, 100))[3] == 0
        assert img.getpixel((1800, 920))[3] == 0
        # Card in lower-left safe zone (y ~ 920, x ~ 120) must be opaque/visible
        assert img.getpixel((120, 920))[3] > 180


def test_video_processor_single_pass_with_like_prompt(tmp_path):
    vp = VideoProcessor(output_dir=tmp_path)
    input_v = tmp_path / "in.mp4"
    output_v = tmp_path / "out.mp4"
    music = tmp_path / "bgm.mp3"
    outro = tmp_path / "outro.mp4"
    like_png = tmp_path / "like.png"
    for p in (input_v, music, outro, like_png):
        p.touch()

    cmd = vp.build_ffmpeg_command(
        input_video=input_v,
        output_video=output_v,
        music_file=music,
        outro_video=outro,
        mute_raw_audio=True,
        like_prompt_png=like_png,
        like_prompt_enable="between(t,150.00,154.50)+between(t,420.00,424.50)",
    )
    cmd_str = " ".join(cmd)
    assert str(like_png) in cmd_str
    assert "overlay=0:0:enable='between(t,150.00,154.50)+between(t,420.00,424.50)'" in cmd_str
    assert "concat=n=2:v=1:a=1" in cmd_str
