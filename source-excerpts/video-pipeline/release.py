"""上線：幾支片一起檢查、列表給人確認、再傳上 YouTube（私人），記下傳了什麼。

    .venv/bin/python tools/release.py <文案名> [<文案名> …]              只檢查、列表，不傳
    .venv/bin/python tools/release.py <文案名> … --go                    檢查都過才傳（私人）
    .venv/bin/python tools/release.py <文案名> … --go --unlisted         傳成不公開
    .venv/bin/python tools/release.py <文案名> … --go --again            已經傳過的也再傳一次

流程（docs/RELEASE.md）：
  1 上片資料夾齊不齊：`assets/upload/<文案名>/` 的成片、封面、上片文字、youtube.json
    （壓片最後一步 `publish.write_package()` 產生的），成片是不是最新那一版
  2 對外的設定逐支列成一張表：標題、分類、語言、隱私、兒童、AI 揭露、封面 —— 傳了改不回來，**先給人看**
  3 `publish.check_youtube()` 的檢查
  4 已經傳過的跳過（`uploaded.json`），不會同一支傳兩次
  5 `--go` 才傳；一支沒過就整批不傳。傳完寫 `uploaded.json`（影片編號、網址、隱私、封面設成沒有）

公開不由這支做：人在 YouTube Studio 自己按。看片（抽格逐頁看）也不由這支做 —— 它印出接觸表的位置，
看過才加 `--go`。
"""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from core import build as build_module          # noqa: E402
from core import long as long_module            # noqa: E402
from core import publish as publish_module      # noqa: E402
from core import youtube as youtube_module      # noqa: E402

FILES = ("video.mp4", "cover.jpg", "上片文字.txt", "youtube.json")


def check(name: str, unlisted: bool) -> tuple[dict, list[str], dict]:
    """一支片：(要傳的設定, 擋下來的原因, 給人看的那一列)。"""
    room = publish_module.UPLOAD_DIR / name
    faults = [f"上片資料夾少了 {one}" for one in FILES if not (room / one).is_file()]
    spec = publish_module.youtube(name)
    long = spec["kind"] == "youtube_long"
    # 長片燒在 Mac Studio，抓回來是 `assets/long/<文案>.studio.mp4`；上片資料夾那支要是它
    film = (long_module.OUT_DIR / f"{name}.studio.mp4") if long else build_module.latest_film(name)
    if film is None or not film.is_file():
        faults.append("還沒壓片")
    elif (room / "video.mp4").is_file() and (room / "video.mp4").stat().st_size != film.stat().st_size:
        faults.append(f"上片資料夾的成片不是最新那一版（{film.name}）—— "
                      + ("把它複製過去" if long else "重跑 publish.write_package()"))
        film = None if long else film
    if long and not (room / "youtube.json").is_file():
        faults.append("長片的標題、說明、設定要寫在上片資料夾的 youtube.json")
    if unlisted:
        # 不公開就不排程：排程公開只能配 private（check_youtube 會擋），不拿掉的話 --unlisted 永遠過不了
        spec["status"]["privacyStatus"] = "unlisted"
        spec["status"].pop("publishAt", None)
    faults += publish_module.check_youtube(spec)
    snippet, status = spec["snippet"], spec["status"]
    done = room / "uploaded.json"
    row = {"文案": name, "標題": snippet["title"],
           "分類": f"{snippet['categoryId']} {publish_module.CATEGORIES.get(snippet['categoryId'], '')}",
           "語言": snippet["defaultLanguage"], "頻道": spec["language"], "隱私": status["privacyStatus"],
           "排程公開": status.get("publishAt") or "（不排程，自己按公開）",
           "兒童": status["selfDeclaredMadeForKids"], "AI 揭露": status["containsSyntheticMedia"],
           "封面": spec.get("thumbnail") or "（沒有）",
           "接觸表": str(film.with_suffix(".contact.jpg").relative_to(ROOT))
                     if film and film.with_suffix(".contact.jpg").is_file() else "（沒有，抽格看過再傳）",
           "傳過": json.loads(done.read_text(encoding="utf-8")).get("url") if done.is_file() else ""}
    return spec, faults, row


def _token_note(which: str) -> str:
    """授權還剩幾天（OAuth app 在測試模式，7 天就失效 —— 使用者要我每次上傳都提醒）。"""
    try:
        path = youtube_module.token_file(which)
    except Exception:                                                 # noqa: BLE001
        return ""
    if not path.is_file():
        return f"⚠ {which} 頻道還沒授權"
    granted = json.loads(path.read_text(encoding="utf-8")).get("granted")
    if not granted:
        # 不拿檔案的修改時間猜：每次換新的存取憑證都會改寫這個檔，猜出來會比實際多好幾天。
        return (f"⚠ {which} 頻道的授權檔沒記授權日期（2026-10-10 之前授權的），不知道還剩幾天；"
                f"測試模式 7 天失效，這個問題還沒解決")
    left = 7 - (time.time() - float(granted)) / 86400
    return f"{which} 頻道的授權大約還剩 {left:.1f} 天（測試模式 7 天失效，這個問題還沒解決）"


def main() -> None:
    args = [one for one in sys.argv[1:] if not one.startswith("--")]
    flags = set(one for one in sys.argv[1:] if one.startswith("--"))
    if not args:
        raise SystemExit(__doc__)
    unlisted, go, again = "--unlisted" in flags, "--go" in flags, "--again" in flags
    checked = [(name, *check(name, unlisted)) for name in args]
    for name, spec, faults, row in checked:
        print(json.dumps(row, ensure_ascii=False, indent=1))
        print("  檢查：" + ("過" if not faults else "；".join(faults)))
    for which in sorted({spec["language"] for _, spec, _, _ in checked}):
        print(_token_note(which))
    bad = [name for name, _, faults, _ in checked if faults]
    if bad:
        raise SystemExit(f"有沒過的，整批不傳：{'、'.join(bad)}")
    if not go:
        print("只檢查。看過接觸表、確認上面那幾格對外的設定，再加 --go 傳。")
        return
    for name, spec, _, row in checked:
        if row["傳過"] and not again:
            print(f"{name} 已經傳過（{row['傳過']}），跳過；要再傳加 --again")
            continue
        got = youtube_module.upload(spec, say=print)
        (publish_module.UPLOAD_DIR / name / "uploaded.json").write_text(
            json.dumps({**got, "when": time.strftime("%Y-%m-%d %H:%M"), "film": spec["file"]},
                       ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        print(json.dumps(got, ensure_ascii=False))


if __name__ == "__main__":
    main()
