"""The script: what will be said, in order, with what on screen and where it
came from.

Everything else follows from this. The narration decides the length, the
length decides how many lines fit, and each line decides what has to be on
screen while it is spoken. Written the other way round -- pictures first, words
fitted afterwards -- you get a clip reel with captions, which is what the
reused-content rules exist to catch.

So a script is not prose. It is a list of lines, each one carrying its own
duration, its own picture, and the source of whatever fact it states. A line
with a claim and no source is a fault, and the page says so.

    90 seconds of Chinese narration is about 400 characters.
"""
from __future__ import annotations

import functools
import hashlib
import json
import re
from pathlib import Path
from typing import Any

from core import utils as utils_module

ROOT = Path(__file__).resolve().parent.parent
SCRIPT_DIR = ROOT / "scripts"
SAFE_NAME = utils_module.name_rule(64)     # 規則在 core/utils.py，四種名字共用

# Measured on news-paced Mandarin. Used to turn a script into seconds before
# anything is recorded, so "90 seconds" is arithmetic rather than a hope.
#
# These read from assets/rules.json rather than being written here, because
# every one of them was also written into a prompt in prose and the two copies
# drift apart without anything noticing.
from core import rules as rules_module

PER_SECOND = rules_module.at("pace.spoken_per_second", 4.5)
LEAST_SECONDS = rules_module.at("pace.least_seconds", 1.9)
# The shared fallback only -- read once, same as the constants above. Not
# what a length gate should actually check a script against: see limit_of().
LIMIT = rules_module.at("length.limit_seconds", 90.0)


def limit_of(script: dict[str, Any]) -> float:
    """How long this particular script is allowed to run.

    Its own `limit_seconds` first (set by `writer.write()` when somebody
    asked for a length other than the shared default), then its format's own
    override, then the shared default in `assets/rules.json`.

    Not `LIMIT` alone: that name is a module-level constant, read once when
    this file was first imported, so every script measured by a running
    process was held to whatever `length.limit_seconds` said at that instant.
    A 70-second script opened on a server that had last read 90 showed
    超長 (or the reverse, silently not), and there was no fix on record
    short of restarting the process. A script now carries the length it was
    actually written for, so re-measuring it later cannot disagree with the
    day it was written.
    """
    own = script.get("limit_seconds")
    if isinstance(own, (int, float)) and own > 0:
        return float(own)
    # 片型**不管長度**（2026-09-10 使用者的決定）。順序是
    # 文案自己的 → 題目的 → rules.json。題目那一層不在這裡問，是因為
    # `writer.write()` 寫的時候就把算好的秒數存進文案了 —— 一份文案身上
    # 永遠帶著它被寫出來時的長度，重新量不會跟寫的那天不一致。
    # 這裡只剩最後的退路，給沒有 limit_seconds 的舊文案。
    #
    # **照這份文案的語言問。**（2026-09-29）同一份骨架德文自然講完是中文的
    # 1.3 倍（docs/BILINGUAL.md 第零節），德文的上限住在 de.json。以前這裡
    # 只問 rules.json，德文版拿到的永遠是中文的 56.6。
    from core import language as language_module              # noqa: PLC0415
    return float(language_module.at(language_module.of_script(script),
                                    "length.limit_seconds", LIMIT))


def limit_gap(which: str | None) -> float:
    """這種語言的片長上限比中文多幾秒。

    另一種語言的文案是從中文那一份長出來的；中文那一份如果自己訂了長度
    （`limit_seconds`，例如 70），另一種語言就是 70 加上這個差，不是退回
    那種語言的預設值 —— 使用者要的「這一支長一點」兩版都要跟著。
    """
    from core import language as language_module              # noqa: PLC0415
    home = float(rules_module.at("length.limit_seconds", LIMIT))
    return round(float(language_module.at(which, "length.limit_seconds", home)) - home, 2)


# 一串拉丁字母。連號和撇號算在裡面（`e-commerce`、`don\'t` 是一個詞）。
LATIN = re.compile(r"[A-Za-z][A-Za-z\'-]*")
# 母音組 —— 音節數的近似。`Netflix` → e、i 兩組；`Massachusetts` → a、a、u、e
# 四組。不完美（`Apple` 的尾巴 e 不發音也算一組），但比逐字母準得多。
VOWELS = re.compile(r"[aeiouyAEIOUY]+")


def _latin_beats(word: str) -> int:
    """這一串拉丁字念出來大約佔幾個中文字的時間。

    **全大寫的縮寫逐字母數** —— `AI` 唸「A-I」是兩聲，`US`、`EU` 同理。
    其餘數母音組，那大致等於音節。

    為什麼要這一支：`spoken_length()` 本來逐字元數，`Netflix` = 7 個字，
    而它唸起來只有兩個中文字的長度。後果是**只要台詞裡有英文，那一句就被
    迫寫得比實際能講的短** —— 而這條流水線的題目一半在講 AI 和串流平台。
    2026-09-12 加了「第一次提到誰就寫出名字」之後，這個高估會直接壓縮掉
    指名的空間，所以兩件事要一起改。
    """
    if len(word) > 1 and word.isupper():
        return len(word)
    return max(1, len(VOWELS.findall(word)))


# 一個阿拉伯數字：千分位逗號、小數點、百分號算在裡面（`1,200`、`3.4%`）。
NUMBER = re.compile(r"\d[\d,]*(?:\.\d+)?%?")
_CN_DIGITS = "零一二三四五六七八九"


def _cn_under_10000(n: int) -> str:
    out, zero = "", False
    for value, unit in ((1000, "千"), (100, "百"), (10, "十"), (1, "")):
        digit = n // value % 10
        if digit:
            out += ("零" if zero and out else "") + _CN_DIGITS[digit] + unit
            zero = False
        elif out:
            zero = True
    return out


def _cn_number(n: int) -> str:
    """整數照中文唸出來的樣子（56 → 五十六、12000 → 一萬二千）。只用來數音節，不拿來顯示。"""
    if n == 0:
        return "零"
    out = ""
    for value, unit in ((10 ** 8, "億"), (10 ** 4, "萬"), (1, "")):
        part = n // value % 10000 if value < 10 ** 8 else n // value
        if part:
            out += _cn_under_10000(part) + unit
    if out.startswith("一十"):
        out = out[1:]                                   # 十五，不是一十五
    return out


def _number_beats(number: str) -> int:
    """一個阿拉伯數字唸出來佔幾個中文字的時間。

    2026-10-13 起中文台詞的精確數字寫阿拉伯數字（`rules.json` 的 `numbers`），而 `spoken_length()`
    本來把數字當成字元數，還先把逗號、小數點、百分號刪掉：「至少56個人」算 6，唸出來是 7；
    「3.4%」被算成「34」兩拍，唸出來是「百分之三點四」六拍。估短了，片子就超時。
    年份（四位數、1000–2199）照逐字唸：「二零二六」四拍。"""
    percent = number.endswith("%")
    digits = number.rstrip("%").replace(",", "")
    whole, _, tail = digits.partition(".")
    if not whole:
        return max(1, len(tail))
    n = int(whole)
    beats = len(whole) if len(whole) == 4 and 1000 <= n <= 2199 and not tail and not percent else len(_cn_number(n))
    if tail:
        beats += 1 + len(tail)                          # 點、再逐字
    if percent:
        beats += 3                                      # 百分之
    return beats


def spoken_length(text: str) -> int:
    """Characters that take time to say. Spaces and Western punctuation do not;
    a Chinese full stop does, because the reader pauses on it.

    拉丁字不逐字母算，照唸幾聲算（`_latin_beats()`）；阿拉伯數字照中文唸出來算（`_number_beats()`）
    —— 這個數字管的是「唸不唸得完」，而排版寬度是 `caption.fits()` 實際量像素，不看這裡。
    """
    text = text or ""
    numbers = sum(_number_beats(found.group()) for found in NUMBER.finditer(text))
    return numbers + _spoken_without_numbers(NUMBER.sub("", text))


def _spoken_without_numbers(text: str) -> int:
    said = re.sub(r"[\s -/:-@]", "", text or "")
    beats = 0
    at = 0
    for found in LATIN.finditer(said):
        beats += len(said[at:found.start()]) + _latin_beats(found.group())
        at = found.end()
    return beats + len(said[at:])


def line_seconds(line: dict[str, Any], last: bool = False,
                 which: str | None = None, topic: str | None = None) -> float:
    """How long this line takes. A stated duration wins -- some lines are held
    on a picture longer than they take to read.

    `last` 是「這是不是最後一句」：收尾有自己的地板（`ending.seconds`）。
    呼叫的人要說，因為一行台詞身上看不出自己排第幾。

    **但贏不過「念得完」。** 存起來那個數字的正當用途只有一個：這一句要在
    畫面上多停一會兒。比念得完的時間**短**沒有任何意義，那一定是錯的 ——
    而錯的後果是字還沒讀完畫面就換掉，沒有例外、沒有 stack trace，只有看
    片的人會發現。

    2026-09-15 量到的：好萊塢那份 30 句裡 17 句的秒數小於念完需要的時間。
    總長剛好對得上（別的句子給多了），所以長度那道門完全看不見。

    怎麼來的：`spine.md` 分秒數當**預算**，`lines.md` 照預算寫字
    （字數 ≤ seconds × read_pace），寫不下要回報 `trouble`。而模型寫超了
    14 句、`trouble` 是空的 —— 它被要求「數一遍」，而數字數正是模型最不
    可靠的事。

    這裡取大的是**讓成品能看**，不是假裝沒事：超支了幾句、因此多了幾秒，
    `measure()` 會算出來（`overspent`）。容許超寫是明說的決定，安靜地超寫
    不是。

    ## 實拍句的長度**現查，不讀存的那個數字**

    給了 `topic` 就去查那一段現在多長。因為切點是可以調的：`/passages` 上把
    一段從 8.63 秒拉長到 9.73，而文案裡存著 8.63 —— 鏡頭就比段落短，那個人
    的話又被切掉一次。沒有例外、沒有測試失敗。

    CLAUDE.md 有一條一模一樣的：「文案存了解析後的秒數，調過切點不會跟著變
    ＝ `clip` 只存編號，`script.clip_of()` 每次現查」。那一條治的是**檔案**，
    而秒數還存著 —— 同一個病只治了一半。

    `topic` 留白就退回讀存的值：這一支有三個呼叫點都在 `script.py` 裡、手上
    都有整份文案，而外面偶爾會拿單獨一句來問（網頁的即時預覽）。
    """
    given = line.get("seconds")
    if topic and is_clip(line):
        cut = clip_of(topic, line)
        if cut and cut.get("seconds"):
            given = float(cut["seconds"])
    if given:
        return max(float(given), pace_seconds(line, last, which))
    return round(spoken_length(line.get("say", "")) / PER_SECOND, 2)


HAND = "hand"


def by_hand(script: dict[str, Any]) -> bool:
    """這一份是人改出來的，還是模型交出來的原稿。

    模型交的那一份**不准被手改覆蓋**（使用者 2026-09-15：「原始的第一版本
    要保存，從第一個版本改的都只能另存新檔」）。理由是它是這個專案唯一
    回答得了「模型到底寫了什麼」的東西 —— `answered.raw` 留著原文，但原文
    是解析前的字串，不是一份看得到門、看得到卡片的文案。

    判準只有一個地方：`answered.way` 的開頭。`writer.take()` 存手改那一份
    的時候寫 `hand:spine` 這種，模型寫的是 `spine`／`full`／`redo:shots`。
    另外記一個布林欄位也可以，但那是第二份會分岔的事實 —— 而舊文案身上
    不會有那一欄，於是它們會被當成手改的，剛好是錯的那一邊。
    """
    return str((script.get("answered") or {}).get("way") or "").startswith(HAND)


def settle(lines: list[dict[str, Any]],
           which: str | None = None,
           topic: str | None = None) -> list[dict[str, Any]]:
    """把每一句的 `seconds` 定案成它真正會停的長度。

    `line_seconds()` 是**讀的時候**才把地板套上去（念不完就拉長、最後一句
    至少 `ending.seconds`），所以檔案裡存的可能比實際短。那對量測沒有影響
    —— `measure()` 走的就是 `line_seconds()` —— 但**送進 prompt 的是檔案裡
    那一份**，於是模型看到的數字跟程式算的不一樣。

    2026-09-15 這件事花掉 997 秒和 $2.23：補畫面那一步的 prompt 裡，定稿
    寫著最後一句 3.11 秒，而同一份 prompt 附的 `visual.md` 寫著「outro 要
    標 6.5」。模型認出矛盾、照定稿抄、然後用一整段文字解釋它為什麼不改
    —— 那段文字裡沒有 JSON，整輪報廢。

    所以要送出去、或要寫回檔案之前，先過這一支。只會往上，不會往下。

    **實拍句例外：它跟著段落走，會往下。** 切點調短了，鏡頭就該跟著短 ——
    「只會往上」那條規矩是為了「念得完」，而實拍句的長度由段落決定，不是由
    存下來那個數字決定（見 `line_seconds()`）。
    """
    out = []
    for index, line in enumerate(lines):
        fresh = dict(line)
        fresh["seconds"] = line_seconds(line, index == len(lines) - 1,
                                        which, topic)
        out.append(fresh)
    return out


def reading_seconds(line: dict[str, Any], which: str | None = None) -> float:
    """唸完這一句的台詞要幾秒。**這條也只有一份。**

    兩個人要這個數字，而且要的是不同的東西：

        pace_seconds()        三條通道之一（這一句至少該停多久）
        writer._ask_narrate() 這一句還剩多少空檔可以塞停頓

    第二個本來自己拼一次，寫成 `spoken_length(say) / rules.read_pace()`
    —— 少了語言那一層。`pace_seconds()` 問的是 `pace.read_per_second` 的
    語言覆蓋，而它問的是 `rules.json` 的原值，於是**英文的句子用中文的
    速度算**，算出來的空檔是假的，而假的空檔不會報錯：模型照著那個數字
    標停頓，門也照著那個數字放行。

    `studio/checkpy.sh` 擋著誰可以直接問速度，就是為了這一類。
    """
    from core import language as language_module
    # **唸的速率，不是讀的。** 2026-09-24 分家：`pace.read_per_second` 從此只
    # 剩「觀眾讀多快」；旁白唸多快是 `narration.spoken_per_second`（拍／秒，
    # 跟 `spoken_length()` 同一個單位；語速 +40% 之後量出來 5.9）。兩個混在
    # 同一個數字裡的時候，語速一改，「讓人讀得完字幕」那條地板也跟著動。
    ear = float(language_module.at(which, "narration.spoken_per_second",
                                   rules_module.at("narration.spoken_per_second",
                                                   rules_module.read_pace())))
    return spoken_length(str(line.get("say") or "")) / ear


def pace_seconds(line: dict[str, Any], last: bool = False,
                 which: str | None = None) -> float:
    """這一句照速度該停多久。**這條公式只有這一份。**

    三條通道取**最慢**的那一條，不是相加：

        地板        least_pace()                     再短的句子也要看得見
        唸台詞      台詞字數 ÷ read_pace()
        讀說明      事實說明字數 ÷ gist_pace()

    相加是 2026-09-11 之前的寫法，等於假設觀眾先聽完再讀，同一段時間收兩次
    錢 —— 那個版本讓每句台詞只剩四到七個字。旁白唸的是台詞，不唸事實說明
    那一行（唸了等於同一件事講兩次），所以耳朵在聽的同時眼睛在讀，兩件事
    平行發生。

    速度都現查，不是凍結在 import 那一刻的模組常數：`pace.narration` 和
    `facts.gist_enabled` 都是會在同一個 process 裡被切換的開關，而常數只
    記得程式啟動那一刻的答案（`script.LIMIT` 已經為這件事出過事）。

    ## 為什麼收成一支

    這條公式 2026-09-15 之前有三份：`writer.fasten()`、`/api/script/lines`、
    以及 `/api/script/line`（單數）。第三份寫的是 `max(1.9, 字數 / 4.6)`
    —— 2.8 寫成 1.9、4.5 寫成 4.6，而且**完全沒有算事實說明那一行**。
    一句 40 字的說明要看 6.2 秒，照那份算出來的秒數觀眾來不及讀。

    沒有人在叫那一支，所以它錯了很久也沒有人知道。`studio/checkpy.sh`
    現在擋著：三個速度只有這個檔案可以問。

    ## 最後一句有第四條地板

    `ending.seconds`：收尾要停夠久，因為看完九十秒的人是在那幾秒決定帶走
    什麼。**只能加長，不能剪短**（使用者 2026-09-15）—— 把收尾寫短不代表
    它該停得比較短。

    這條以前只活在 prompt 裡（`spine.md` 寫「最後一句 {ending.seconds} 秒」），
    程式沒有任何地方認它。模型在骨架那一步照做了，而人手改最後一句之後
    那 6.5 秒就變成 3.11 秒 —— 一支片的收尾縮掉一半，沒有任何東西出聲。
    """
    # 三個速度都照語言。**漏掉這一格的樣子**：英文的說明那一行用中文的速度
    # 算（6.5 字元/秒），一則 135 字元的英文說明就要 20.8 秒 —— 於是每一句
    # 的地板都被撐高，一支 58.65 秒的片變成 75.28 秒，然後撞上片長上限。
    # 2026-09-19 第一支英文片就是這樣被擋下來的。
    from core import language as language_module
    eye = float(language_module.at(which, "pace.gist_per_second",
                                   rules_module.gist_pace()))
    floors = [float(language_module.at(which, "pace.least_seconds",
                                       rules_module.least_pace())),
              reading_seconds(line, which),
              spoken_length(line.get("gist", "")) / eye]
    if last:
        floors.append(float(rules_module.at("ending.seconds", 0) or 0))
    return round(max(floors), 2)


REAL_AIM = rules_module.at("borrowed.aim", 0.5)
REAL_LEAST = rules_module.at("borrowed.least", 0.5)
REAL_MOST = rules_module.at("borrowed.most", 0.65)
CLIP_LEAST = rules_module.at("borrowed.clip_least", 0.5)
DRAWN = "自製"
# 第四種鏡頭的前綴。用前綴而不是另外一個欄位來分類，是因為 `is_real()` 收到
# 的只有 `show` 那一個字串 —— 換成看欄位的話，這個判斷就得改成到處傳整行。
STOCK = "情境"

# 一句的 clip 欄位長什麼樣：只有編號，「C7」這種。
CLIP_REF = re.compile(r"C\d+")

# 一句的 stock 欄位長什麼樣：一樣只有編號，「V7」這種。跟 `pic`／`clip`
# 同一個做法 —— `fasten()` 存主鍵，檔案每次現查。
STOCK_REF = re.compile(r"V\d+")


def source_of(topic: str, pk: str) -> dict[str, Any] | None:
    """一個素材主鍵現在指著哪一筆。查不到回 None。

    四種素材四個地方，但呼叫端只需要知道主鍵 —— 這支負責去對的地方找：

        P  照片     題目檔的 sources.images
        C  段落     assets/passages/<題目>.json
        V  情境影片  broll 的共用池
        B  背景圖    backgrounds 的共用池

    **照主鍵找，不照位置。** 位置會漂：補一張照片、重切一次段落，同一個
    編號就指向別的東西，而且沒有任何地方會報錯。
    """
    pk = str(pk or "")
    if not pk:
        return None
    if pk[0] == "P":
        from core import topic as topic_module
        # `peek()` 不是 `load()`：這裡只查一筆，不改它。一份文案裡每個 P 編號
        # 都會走這一趟，`/api/gates` 一次請求走了 128 次（2026-09-24）。
        rows = topic_module.peek(topic)["sources"].get("images") or []
    elif pk[0] == "C":
        from core import passages as passages_module
        rows = passages_module.stored(topic)
    elif pk[0] == "V":
        from core import broll as broll_module
        rows = broll_module.library().get("clips") or []
    elif pk[0] == "B":
        from core import backgrounds as backgrounds_module
        rows = list((backgrounds_module.pool().get("images") or {}).values())
    else:
        return None
    return next((one for one in rows if str(one.get("pk") or "") == pk), None)


def file_of(topic: str, pk: str) -> str:
    """那個主鍵的檔案在哪。查不到回空字串 —— 讓呼叫端自己決定要不要當成錯。"""
    return str((source_of(topic, pk) or {}).get("file") or "")


def clip_of(topic: str, line: dict[str, Any]) -> dict[str, Any] | None:
    """這一句的 clip 編號，現在指著哪一段。

    一句只存編號，不存檔名和起訖 —— 那兩樣存在 `assets/passages/<題目>.json`
    裡，而那份可能在文案寫完之後被人在 `/passages` 調過。存解析後的字典是
    同一個數字的第二份：那份會凍在 `fasten()` 跑的那一刻，之後不管切點被
    調成什麼樣，文案永遠指著舊的。所以每次都在這裡現查，不在寫文案的時候
    查一次就存死。

    ## 照主鍵找，不照位置

    `C55` 是那一段的**身分**，不是它排第幾。這裡本來寫 `rows[index - 1]`，
    而 T2 那個題目切出 23 段、編號是 C47 到 C69（`keys.issue()` 是跨重切
    累加的，位置和號碼從第二次切開始就對不上）。於是 `C55` 去拿 `rows[54]`
    —— 超出範圍，回 `None`，壓片停在「第 1 句的影片段落 C55 找不到剪好的
    檔案 —— 到 /passages 確認這個題目切過了」。而段落切過了，檔案也在。

    **這個形狀 2026-09-09 一天之內出現過五次**（V 編號當索引、卡片背景當
    索引…），`facts.codes_of()` 就是為它寫的。這一支是漏網的第六個。

    比位置錯更糟的是**沒有超出範圍的時候**：23 段的題目要 `C10`，
    `rows[9]` 是一段真實存在、但完全不相干的影片 —— 壓得出來，不報錯，
    只有看片的人會發現配錯了。

    找不到就回 `None`，讓呼叫的地方自己決定要不要當成錯。
    """
    if not is_clip(line):
        return None
    from core import passages as passages_module
    rows = passages_module.stored(topic)
    code = str(line["clip"])
    return next((one for one in rows if str(one.get("pk") or "") == code), None)


def sync_card_title(line: dict[str, Any], say: str,
                    was: str | None = None) -> None:
    """把新的台詞同步進卡片標題，只對這兩種卡有意義。

    `word` 卡的規則本來就是「畫面 = 複製這句話」；`outro` 卡的規則是
    `unsigned()` 剛加的那條——`say` 要逐字出現在 `title` 的結尾。兩者說的
    都是「`title` 該跟 `say`長得一樣」，只是不用每次手動把兩邊各改一次。

    只做這兩種：其他卡的 `title`／`value`／`items` 是刻意寫成跟 `say`
    不同的標籤（`say`「五十趴關稅，兩百億商品」配的 `ring` 卡是「五十趴
    關稅涵蓋」）——同步過去會悄悄蓋掉那個標籤，而且沒有任何一道門看得出來。

    手動加的換行不會保留：這裡直接整句蓋掉 `title`，下一次改台詞會再蓋
    一次。要保留特定斷行，改完台詞後用卡片編輯器手動調一次即可。

    **結尾卡只換尾巴。** 它的 `title` 是「前導一行＋台詞」（`unsigned()` 要的
    是台詞出現在**結尾**，不是等於），整句蓋掉會把前導那一行吃掉。所以：
    舊台詞（`was`）是 title 的尾巴就只換那一段；不知道舊的、或對不上，
    就整個換成台詞 —— title 裡的 `\n` 分不出是前導還是台詞自己折的行
    （2026-09-21 D17 那一份是後者，「換最後一行」把前半句印了兩次），
    而折行現在由 `cards.outro_title()` 照句子邊界算，手寫的斷行本來就不必留。
    2026-09-21 D17 的 mend 把結尾那一句從「不會發生第二次」改成「不會有
    第二次」，而 title 沒人動 —— `unsigned` 當場擋下，因為 mend 那一步從來
    沒叫過這一支。
    """
    card = line.get("card")
    if not isinstance(card, dict):
        return
    if card.get("kind") == "word":
        card["title"] = say
    elif card.get("kind") == "outro":
        title = str(card.get("title") or "")
        if was and title.replace("\n", "").endswith(was):
            card["title"] = title.replace("\n", "")[:-len(was)] + say
        else:
            # **不知道舊台詞的時候，前導那幾行要留著。**
            #
            # 結尾卡的標題是「前導（可有可無）＋台詞」。整份換成台詞會把前導
            # 吃掉 —— 2026-09-24 量過，14 份現有文案中招（「又壞一次，沒人
            # 負責／執行長 Martin Rolfe 沒走…」會只剩後半）。
            #
            # 判準不靠行數（整句台詞也可能被折成兩行）：**逐行問「這一行在
            # 台詞裡嗎」**。不在的就是前導，留著；從第一個在台詞裡的那一行
            # 開始，整段換成台詞。
            flat = say.replace("\n", "")
            rows = [one for one in title.split("\n") if one.strip()]
            lead = []
            for one in rows:
                if one.strip().strip("，。、：；！？") in flat:
                    break
                lead.append(one)
            card["title"] = ("\n".join(lead) + "\n" + say) if lead else say


def is_outro(line: dict[str, Any]) -> bool:
    """這一句是不是結尾卡。

    結尾卡跟別的卡不是同一種東西，所以問它的地方不只一個（`ending` 那道門、
    `card_runs()` 把它排除在共用底之外）。「`card.kind` 是不是 outro」寫成
    兩份，就是等它們哪天分岔 —— 一邊當它是結尾、一邊當它是普通卡片。
    """
    card = line.get("card")
    return isinstance(card, dict) and str(card.get("kind")) == "outro"


def is_clip(line: dict[str, Any]) -> bool:
    """Whether this line runs a piece of the source video rather than a still.

    The first shorts were built entirely from cards and photographs -- five
    videos were downloaded per topic and used only as a place to take
    screenshots from. Nothing on screen ever moved. With no narration that is
    the whole of the medium thrown away: a still of a crowd cannot say that
    something is happening, and something happening is what holds anyone past
    the third second.

    So half the borrowed time has to move, and `measure` reports whether it
    does.

    A line stores only the passage number it points at ("C7"), not the file
    and seconds -- those live in `assets/passages/<topic>.json`, where a
    person may retime the cut in `/passages` after the script was written.
    Storing the resolved dict was the second copy of a number that drifts:
    the script would go on pointing at whatever start and end were current
    the moment `fasten()` ran, deaf to anything retimed afterwards. So this
    only checks the shape; `clip_of()` resolves it, fresh, every time.
    """
    return bool(CLIP_REF.fullmatch(str(line.get("clip") or "")))


def is_stock(line: dict[str, Any]) -> bool:
    """Whether this shot is a stock clip from the shared pool.

    The fourth kind. It moves, and it is not evidence -- a lit substation at
    dusk belongs to no topic, so it can carry rhythm but never a claim. That
    distinction is the whole reason it is its own kind rather than a `clip`:
    if it counted as borrowed footage, the floor that exists to force real
    pictures onto the screen could be met with mood.

    兩種形狀都認得。這一支本來只認 `{"file": …}` 字典，而 `fasten()` 早就
    改成存主鍵（`"V7"`，跟 `pic`／`clip` 同一個做法）—— 於是每一句整句用
    情境影片的都被判成「不是情境影片」，而**沒有任何地方報錯**：

        stock_share      九份文案全報 0，其實有兩份用了 7 句
        moving_share     T25-D1 報 30%，實際 45%
        /scripts 的標籤   「情境影片」那一格永遠不會亮
        undrawn 門       情境影片被當成「沒說這張卡怎麼畫」
        cardrun 門       情境影片被算進「連續幾句都是卡片」
        壓片             掉進最後那個 else（＝當成卡片），KeyError: 'card'

    最後那一項是唯一會出聲的，而它出聲的地方離原因有 500 行。前五項就是
    這個專案最怕的那種：跑完了、顯示完成、數字是零。

    **只認一種形狀**。磁碟上沒有任何一份文案是字典形狀的（都經過
    `fasten()`，它只放行 V 編號），所以多認一種只是把「兩份會分岔的
    邏輯」再養一次 —— 而這一次的錯就是那樣來的。
    """
    return bool(STOCK_REF.fullmatch(str(line.get("stock") or "")))


def moves(line: dict[str, Any]) -> bool:
    """Whether anything on screen is moving. Cards move too, but they move the
    way type moves; this asks whether a camera was running."""
    return is_clip(line) or is_stock(line)


def is_card(show: str | None) -> bool:
    """這一格是不是我們畫的卡片。**「自製」這兩個字只在這裡比對一次。**

    以前這個判斷散在三個地方，而三個地方給出三種答案（2026-09-16 量的，
    同一支片 T2-D8）：

        is_real() 的 not startswith(DRAWN)   42%   ← 只有卡片
        /scripts 的 100 − 實拍               47%   ← 卡片 ＋ 情境影片
        rights_of() 的 not is_real()         47%   ← 同上，而且它印在版權表上

    後兩個把情境影片算成「我們畫的」。那在版權表上是一句假話：一支 Pexels
    的空景被標成自製。三種說法沒有一種錯到會出事，但**沒有兩個人能拿同一個
    詞討論同一件事**，而那就是這一支存在的理由。
    """
    return (show or "").strip().startswith(DRAWN)


def drawn(line: dict[str, Any]) -> bool:
    """這一句是不是一張我們畫的卡片。**問資料，不問散文。**

    `is_card()` 比對的是 `show` 那句話（「自製：一句話佔滿畫面」），而那句話
    是模型寫的 —— 它漏寫的時候，這一句在資料上明明有整包 `card`（kind、
    title、drawn、背景都齊），在散文上卻什麼都不是。

    2026-09-21 撞到：一份 argue 的五張卡全部沒有 `show`，於是
    `measure()["card_share"]` 算出 **0%**，而 `cardbound`（卡片不准超過一半）
    就這樣安靜地過了 —— **「沒有卡片」和「有卡片但沒人報」在畫面上一模一樣**。
    同一份文案的 `undrawn` 卻過得好好的，因為那道門問的是 `line["card"]`。
    一個問題兩個答案，而兩個答案都沒有錯到會報錯。

    資料優先、散文墊背：舊文案可能有 `show` 而 `card` 還沒解析出來。
    """
    return bool(line.get("card")) or is_card(line.get("show"))


def is_real(show: str | None) -> bool:
    """Whether this shot is a photograph or footage rather than a card we drew.

    Told apart by what the shot says it is, and everything that is not drawn
    counts: a stock photograph, one from Commons, a frame lifted from the news.
    All three do the job a card cannot -- they look like the world -- and a
    video made only of cards is dull however good the cards are.

    Named for what it measures. It was called is_borrowed while the vocabulary
    was CNN and 原畫面; the vocabulary changed to 示意/真實/新聞畫格 and the
    check went on looking for words nobody was writing, so it reported no
    footage at all in a script full of it.
    """
    # 情境 跟 自製 一樣不算：兩者都不是「這件事」的畫面。情境影片看起來
    # 像世界，但不像世界的這一塊 —— 算進實拍的話，那條逼真實畫面上場的
    # 下限就可以用天氣和車流填滿。
    #
    # **這一支回答的是「是不是這件事的畫面」，不是「是不是別人的東西」。**
    # 那兩個問題現在共用這一個數字（`even` 的 65% 上限問的是後者），而它們
    # 指的不是同一群東西：Pexels 的泛用照片算進這裡，卻是免費授權；情境影片
    # 同樣是 Pexels 的檔案，卻不算。T3-D1 兩個答案差 39 個百分點。
    # 「是誰的東西」有正確的那一份 —— `rights()` 的四類，而沒有門在讀它。
    #
    # 「情境」那個前綴只在這一行比對。曾經有一支 `says_stock(show)` 讓別處
    # 也問得到「這一句宣告自己是情境嗎」，2026-09-16 拿掉了：它跟
    # `is_stock(line)`（看 `stock` 那一欄有沒有 V 編號）在所有正常資料上
    # 完全等價（95 句實測 0 句不一致），而它唯一擋得住的情況 —— 模型寫了
    # 「情境：…」卻沒寫 `stock` —— prompt 明文要求相反（「只寫編號，不用寫
    # `show`」），而且從來沒有量到發生過。**留著防禦一個推理出來的失敗，
    # 代價是每個讀的人都要先分清楚兩支長得一樣的函式。**
    head = (show or "").strip()
    return bool(head) and not is_card(head) and not head.startswith(STOCK)


def gathered(script: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
    """這個題目的素材對照表。**同一份題目只組一次**（見 `_gathered()`）。"""
    from core import topic as topic_module
    who = str(script.get("topic") or "")
    try:
        stamp = topic_module.path_for(who).stat().st_mtime_ns
    except (ValueError, FileNotFoundError, OSError):
        stamp = 0
    return _gathered(who, stamp)


@functools.lru_cache(maxsize=8)
def _gathered(who: str, _stamp: int) -> tuple[dict[str, Any], dict[str, Any]]:
    """What the topic knows about this script's pictures and footage.

    **快取的是「這個題目」的對照表，不是「這份文案」的** —— 它從頭到尾只用
    到 `script["topic"]`。同一題底下 21 份文案共用同一份，而題目檔一存
    （mtime 變）就自己重組。2026-09-24 之前每一道門各自叫一次，`/api/gates`
    一次請求把同一份 390KB 的題目讀了 450 次、10.5 秒。

    **回的字典不准改**（跟 `topic.peek()` 同一條規矩）：它是共用的那一份。


    Here rather than in whoever happens to be calling. The credit line went
    missing from a finished film because this join lived in the web handler
    only, so the builder had no way to know which channel a file came from and
    passed an empty string; the check that would have caught it could not run
    either, for the same reason. A check that depends on the caller
    remembering to supply its evidence is a check that will not run on the day
    it matters.
    """
    from core import topic as topic_module
    try:
        pile = topic_module.peek(who)
        # 用主鍵當鍵，因為文案存的是主鍵。以前用檔案路徑，是因為 `fasten()`
        # 把 P18 換成了路徑 —— 換掉之後這裡跟著改，讀取點都不用動。
        pictures = {item["pk"]: item for item in pile["sources"]["images"]
                    if item.get("pk")}
        footage = {item["file"]: item for item in pile["sources"]["videos"]
                   if item.get("file")}
    except (ValueError, FileNotFoundError):
        pictures, footage = {}, {}
    # 卡片背景（`bg`／`bg_search`）跟這個題目自己收的素材是兩個不同的池子
    # ——`card.bg` 可能指到 `assets/backgrounds/` 那個跨題目共用的池子，不
    # 在 `pile["sources"]["images"]` 裡。這裡合併進來，這樣 `unpicked`／
    # `unchecked`／`uncredited` 才問得到那張圖，不會把它當成「不是這個
    # 題目收的圖」而誤擋。
    from core import backgrounds as backgrounds_module
    for file, item in backgrounds_module.images_by_file().items():
        pictures.setdefault(file, item)
    # 這個題目自己的圖**再用檔名進來一次**。`card.bg` 是唯一還存路徑的欄位
    # （`pic`／`stock`／`from`／`clip` 都改成主鍵了），而這份字典改用主鍵當鍵
    # 之後，一張自己收的圖被拿去當卡片背景就會被判成「不是這個題目收的圖」
    # —— 圖在清單裡、檔案也在，門卻擋下來。
    #
    # 兩種鍵混在同一份字典裡不好看，但它誠實地反映了現在的狀態：兩種欄位
    # 用兩種指法。真正的修法是 `bg` 也存主鍵、畫的時候才解析成路徑。
    for item in list(pictures.values()):
        if item.get("file"):
            pictures.setdefault(str(item["file"]), item)
    return pictures, footage


# Every gate, in one place, with what it is actually testing.
#
# `kind` is the part worth writing down, because the gates are not all the
# same kind of check and their reliability differs accordingly:
#
#   frame     the thing the viewer will see. Nothing in between -- strongest
#   script    the script's own internal consistency; needs no other file
#   join      the seam between the script and the pile it was written from
#   declared  a claim the writer made. Cannot see the thing itself -- weakest
#   sequence  the film as an ordered run of shots rather than line by line
#
# The page at /gates reads this, so there is one list rather than one per
# reader. `blocks` says whether build() refuses; build() reads it too.
GATES = [
    ("shapeless",  "結構不對",           "script",   True,
     # 「轉要落在前幾成」**各片型不一樣**，所以這裡不寫數字：`unfold` 和
     # `story` 的 `turn_before` 是 0（那兩種的力氣在累積，趕著翻轉會把累積
     # 趕掉），只有 `argue` 才有那條線。寫一個固定的百分比，就是對三個片型
     # 裡的兩個說謊。
     "四個角色都要在、順序不能亂、每一種都要夠多句；"
     "有些片型還要求「轉」落在前面某一段（片型檔的 structure.turn_before）"),
    ("stale",      "另一版後來改過了",      "script",   True,
     "這一份跟它長出來的那一份共用骨架和畫面。那一份改了引哪則事實、"
     "換了一張照片，這一份不會跟著改，而兩邊各自合法、各自過門"),
    ("hollow",     "台詞填不滿鏡頭",       "script",   False,
     # 門檻現查，不寫死 —— 而「怎麼量出來的」是改動的歷史，屬於 docstring，
     # 不屬於這一行（這一行印在 /gates 上，要回答的是「現在擋什麼」）。
     f"唸完只要一秒而鏡頭有四秒半 —— 那不是留白，是這一句沒講完。"
     f"填不到 {rules_module.at('pace.least_filled', 0.35):.0%} 就出聲，"
     f"實拍句不算（那一格的空檔是影片裡的人在講話）"),
    ("tiny",       "結尾卡的字被縮到看不見", "script",   False,
     "最後一句會被放大印成結尾卡的主體，而 `fits()` 沒有下限 —— "
     "寫長了不報錯，只會縮成一行比摘要還小的字"),
    ("echoed",     "說明重複",            "script",   False,
     "事實說明那一行只有兩行，要補台詞沒說的東西 —— "
     "台詞已經有的數字再寫一次，或跟另一句的說明一字不差，等於那兩行沒有用"),
    ("resaid",     "口說稿對不上台詞",     "script",   True,
     # 改了台詞不重寫口說稿，成片唸的和字幕印的都還是舊那一句，而文案頁上
     # 是新的。逐字比對分不出來（narrate 本來就會換詞），所以記指紋。
     "`read` 寫的時候蓋了當下那句 `say` 的指紋；台詞後來改過就對不上"),
    ("misread",    "旁白標記不合法",       "script",   False,
     # 標旁白那一步只准動標點。拿掉標點之後跟 say 不一樣，就是改了字 ——
     # 而改了字不會報錯：唸出來還是通順的一句話，只是不是我們定稿的那一句。
     "`read` 拿掉標點要跟 `say` 一模一樣；停頓和語速只能是 "
     "`rules.narration` 那兩份清單裡的值；停頓不能超過這一句現成的空檔"),
    ("spelled",    "數字拼成字",          "script",   True,
     # 英文字幕照口說稿逐字出，拼成字的年份就是畫面上一串字母（2026-10-09：nineteen ninety-four）。
     # 那個語言的字幕慣例是寫數字，合成器看到數字也唸得對。只管英文，見 `spelled()`。
     "英文的台詞、口說稿、說明，十以上的數字要寫阿拉伯數字（1994、2,000 years、September 30）"),
    ("unsourced",  "沒填出處",           "script",   False,
     "有 say 就要有 from —— 只看空不空，填什麼不看"),
    ("unpicked",   "沒有畫面",           "join",     True,
     "指的檔案要存在，而且要是這個題目收的。別題的照片檔案也存在"),
    ("unchecked",  "用了現在不能用的圖",    "join",     True,
     "挑圖那兩份清單只給 usable 的圖，這裡在壓片前重問一次同一個問題 ——"
     "抓的是繞過清單的第四條路，和挑完之後才被踢掉的"),
    ("stand_in",   "圖庫的人站在名字底下",  "join",     True,
     "卡片底用了圖庫裡有人的照片 —— 陌生人的臉配上真人的名字，"
     "觀眾會當成本人；那跟編一個人出來是同一件事"),
    ("undrawn",    "沒說卡片怎麼畫",       "script",   True,
     "show 寫「自製」就一定要有 card"),
    ("uncredited", "引用的畫面沒有出處",    "frame",    True,
     "借來的每一格都要能燒上「畫面來源：某家」"),
    ("late_key",   "核心詞太晚出現",       "script",   False,
     f"封面主標 *…* 包起來的那幾個字，第 {rules_module.at('structure.key_by_line', 3)} "
     "句之內要唸出來。觀眾是為了它點進來的"),
    ("samey",      "連續太多張長一樣",     "sequence", True,
     f"同一種卡連續超過 {rules_module.at('cards.same_kind_run', 3)} 張。"
     "單張都好，排在一起是投影片"),
    ("unsigned",   "沒有結尾頁",          "frame",    True,
     "最後一句要是 outro：帶得走的一句話 + 回顧 + 頻道標記"),
    ("simplified", "簡體字",             "frame",    True,
     "say／show／note 三個欄位逐字判。OpenCC 兩次轉換交叉比對"),
    ("card_wrong", "卡片畫不出來",         "script",   True,
     "每種卡需要的欄位。bars 的長度要是數字，不能是「超過 1/3」"),
    ("clipped",    "台詞會被字幕區截掉",    "frame",    True,
     "一句斷成三行還放不完，尾巴就會消失，而且只在燒上去的畫面裡看得到"),
    ("cropped",    "新聞畫格被裁掉一半",    "frame",    True,
     "從影片截下來的畫格不能用 fill —— 台標、下標、圖表的標籤全在兩側，"
     "裁成滿版只留中間三分之一的寬度，那些字必然消失"),
    ("unrooted",   "引原文的事實不夠",     "join",     True,
     "報導延伸片型專用：這支片是從一篇報導出發的，引用的事實裡至少要有幾則"
     "真的來自那一篇。數字在片型的 seed.least_facts，其他片型沒有這一欄"
     "就不生效"),
    ("cardbound",  "卡片佔太多",          "sequence", True,
     "實拍要佔滿一半的時間。上限守了半年，下限沒有人守 —— 一張卡接一張卡"
     "的成品每一道門都過得去，因為它是有聲音的簡報，不是壞掉的影片"),
    ("cardrun",    "連續太多句都是卡片",   "sequence", True,
     "連續超過幾句都是卡片，中間至少要有一句情境影片。samey 管的是「同一種"
     "形狀」連幾張，cardbound 管的是卡片佔幾秒 —— 中間「連著幾句沒有東西"
     "在動」沒有人在看。數字在 cards.card_run"),
    ("cover_bad",  "封面出不去",          "script",   True,
     "縮圖是唯一在別人點進來之前看得到的一格。主標縮到讀不到、"
     "標點被推到行尾、沒挑照片、挑到別家電視台的截圖 —— "
     "每一種都不會報錯，只會讓這支片沒有人點"),
    ("extras_lost", "卡上加的東西會不見",  "frame",    True,
     "在版面視窗上加到卡片裡的圖和字。畫的時候壞的那一筆會被跳過、卡照畫完"
     "（一張少一個裝飾的卡比一支壓不出來的片好），所以檔案被搬走、座標拖出"
     "畫面，成片上就是那個東西安靜地不見 —— 沒有例外、沒有測試失敗"),
]

# One frame of slack on the length, and it is not a fudge: a film cannot be
# shorter than its own frames, so an overrun below that is arithmetic rather
# than length. It lives here because two readers needed it and only build()
# had it -- the page listing every script reported a shipped 90.01s film as
# too long while the builder had accepted it, which is how a gate loses its
# authority.
SLACK_SECONDS = round(1 / 30, 4)


def slack_for(measured: dict[str, Any]) -> float:
    """這一支片可以超出幾秒。

    兩種寬容，理由不一樣，所以是兩個數字相加：

        一格畫面     0.033 秒。片子不可能比自己的畫格短，那是算術不是長度
        length.over  上限的百分比。**這一項是給人的**：一支 90.48 秒的片被
                     擋下來要整份重寫（十幾分鐘、一塊多美金），而那 0.48 秒
                     觀眾看不出來

    數字在 `assets/rules.json` 的 `length.over`，片型可以自己覆蓋。設 0 就
    回到只有一格畫面的寬容。
    """
    limit = float(measured.get("limit") or 0.0)
    share = float(rules_module.at("length.over", 0.0) or 0.0)
    return SLACK_SECONDS + limit * share


def runs_over(measured: dict[str, Any]) -> bool:
    """Whether this really runs over, as opposed to rounding over.

    Not called `too_long`: that name was already taken further down this same
    file by a function about captions being clipped, and Python shadows
    silently. Mine was defined first, so every caller got the other one --
    build() passed a `measured` dict to a function expecting a script, and the
    length gate stopped working. Nothing raised, because the wrong function
    happily returned an empty list, and an empty list is a false in Python and
    a true in JavaScript, so the page marked every film as too long.
    """
    return measured.get("over", 0.0) > slack_for(measured)


def over_limit(measured: dict[str, Any]) -> tuple[bool, str]:
    """成片有沒有超出片長上限。

    上限照順序找：這份文案自己的 `limit_seconds`（`writer.write(seconds=…)`
    設的）→ 片型檔案 → `rules.json` 的 `length.limit_seconds`。留一格的寬容
    （`SLACK_SECONDS`），因為每一句的秒數是算出來的，加總會有捨入 ——
    一支長了 0.01 秒的片被擋下來，那不是品質問題。

    2026-09-07 實測：12 份外部模型寫的文案，**10 份超長**。request 上明寫
    片長，它們寫滿句數就交，沒有回頭加總每一句要念多久。
    """
    if not runs_over(measured):
        return True, ""
    return False, (f"長 {measured['seconds']}s，超出上限 {measured['over']}s"
                   f"（可以超出 {slack_for(measured):.2f}s）")


def spread_even(measured: dict[str, Any]) -> tuple[bool, str]:
    """借來的畫面有沒有太多，以及有沒有平均分布在三段裡。

    兩個條件一個欄位：比例不能超過 `borrowed.most`，而且**開頭、中間、結尾
    三段都要有**。一整團擠在一起看起來像別人的片 —— 前三十秒全是新聞畫面、
    後六十秒全是自製卡，那不是一支引用了素材的片，是兩支接在一起。

    ## 這一項曾經沒有任何地方在擋

    它算得出來、`/gates` 和 `/scripts` 兩頁都顯示、而 `build()` 手寫的那兩個
    檢查漏了它（2026-09-07 發現）。而那兩個手寫檢查的旁邊正好寫著「一個算得
    出來、顯示在頁面上、卻不能阻止任何事的數字，就是一個會被忽略的數字」——
    當時補了片長和會動比例，漏了這一個。

    所以現在 `build()` 照 `SUMS` 這份清單跑，往清單裡加一項就自動生效，
    不用有人記得回頭改 `build()` —— 而「記得回頭改」是這個專案從來沒有守住
    過的那種規則。
    """
    if measured.get("even"):
        return True, ""
    # 兩個條件一個欄位，所以訊息要說**是哪一半不合**。`spread` 早就在
    # measure() 的回傳裡了，寫「比例超了，或者沒分在三段裡」是把已經知道的
    # 答案退回成一個選擇題 —— 讀訊息的人得自己再去查一次。
    share, most = measured["borrowed_share"], REAL_MOST * 100
    empty = [name for name, n in zip(("開頭", "中間", "結尾"),
                                     measured.get("spread") or (1, 1, 1)) if not n]
    said = []
    if share > most:
        said.append(f"實拍佔 {share}%，上限 {most:.0f}%")
    if empty:
        said.append(f"{'、'.join(empty)}整段沒有實拍")
    return False, "；".join(said) or "實拍比例與分布不合"


def clip_cap(pages: int, script: dict[str, Any] | None = None) -> int:
    """一支片最多幾段影片：頁數 × `borrowed.clip_pages_most`，無條件捨去，至少一段。
    門（`clip_pages`）、會動的那道門的第二個過關條件、spine 的 prompt 都問這一支。"""
    # 片型自己寫了就用片型的；沒有才照文案的語言讀（`rules.lang_at()`）。`rules.of()` 在片型沒寫時
    # 直接讀共用那一格，走不到語言那一層，所以這裡自己判斷。
    own = ((rules_module.house((script or {}).get("format")).get("borrowed") or {})
           .get("clip_pages_most"))
    share = float(own if own is not None else
                  rules_module.lang_at("borrowed.clip_pages_most", (script or {}).get("language"), 1.0)
                  or 1.0)
    return max(1, int(pages * share + 1e-9))


def clip_pages_within(measured: dict[str, Any]) -> tuple[bool, str]:
    """影片段數不超過上限（`borrowed.clip_pages_most`）。

    使用者 2026-10-02：spine 的實拍只有下限沒有上限，T21 挑了 4 段 26.4 秒（3 段 21.4 秒就夠），
    英文版補救用到頂還超 3.7 秒 —— 字數公式每段影片只扣 0.8 秒，影片本身多長沒算進去。
    """
    have, cap = int(measured.get("clip_pages") or 0), int(measured.get("clip_pages_most") or 0)
    if not cap or have <= cap:
        return True, ""
    return False, f"影片 {have} 段，上限 {cap} 段（頁數的 {rules_module.at('borrowed.clip_pages_most', 0):.0%}）"


def still_moving(measured: dict[str, Any]) -> tuple[bool, str]:
    """借來的時間，至少一半要是會動的片段，不能全是靜照。

    這支片沒有旁白 —— 台詞是燒在畫面上的字。**動態是唯一還在動的東西**：
    借來的畫面全是靜照的話，觀眾看到的是一份有背景音樂的簡報。

    下限是 `borrowed.clip_least`。它跟 `borrowed.least` 相乘就是「影片段落
    佔總長的下限」，而那個乘積由 `rules._derived()` 算出來填進 prompt ——
    不是手寫的散文，所以改任一邊、prompt 跟著變。

    2026-09-07 實測擋住了兩題共 6 份文案：「AI資料中心推高電費」一段影片段落
    都沒有（YouTube 擋下載，28 支一支都沒抓到），會動比例 0%；「科技巨頭買下
    好萊塢」三份都是 39-40%。而擋得對 —— 那會是九十秒的幻燈片。
    """
    if measured.get("still_enough"):
        return True, ""
    return False, (f"只有 {measured['clip_share']}% 的實拍會動，至少要一半"
                   f" —— 無旁白的片子，動態是唯一還在動的東西")


# 整片的三個數字。一個數字加一個判定，不是一串「第幾句錯了」——形狀跟
# GATES 不一樣，所以分兩份清單（混進去的話「哪一句」那一欄永遠是空的）。
#
# 分兩份是對的；錯的是 `build()` 只照 GATES 迴圈跑，另外**手寫**兩個 if 檢查
# 這裡的頭一項和末一項 —— 手寫的那份漏了中間那個 `even`。現在兩邊都照清單
# 跑，兩份清單、兩個迴圈、沒有手寫的。
#
# 欄位跟 GATES 一樣：(名字, 說法, 誰的責任, 擋不擋, 為什麼)。一樣，是因為
# `/gates` 那一頁用同一張卡去畫這兩份 —— 少給一個欄位，頁面就會自己補一個
# 假值，而它補過三個（說明空白、一律「會擋」、抓到處數一律 0）。
SUMS = [
    ("over",         "超過片長上限",   "frame", True,
     "成片長度。上限先看這份文案自己的 limit_seconds，"
     "沒有就看片型，再沒有才是 rules.json 的 length.limit_seconds"),
    ("even",         "實拍比例與分布", "frame", True,
     f"借來的畫面 ≤{REAL_MOST:.0%}，而且三段都要有。"
     f"一整團擠在一起看起來像別人的片"),
    ("still_enough", "會動的畫面夠",   "frame", True,
     "借來的時間至少一半要是會動的片段，不能全是靜照；"
     "或影片段數已經到上限（clip_pages_most）"),
    ("clip_pages",   "影片段數在上限內", "frame", True,
     "影片段落最多佔頁數的 borrowed.clip_pages_most（0.3 ＝ 10 句最多 3 段）。"
     "多一段影片，字數公式只少扣 0.8 秒，成片會超長"),
]

# 名字 → 那一支判定函式。`build()` 擋片用這裡，`/gates` 抓說明也用這裡，
# 不各自寫一份對照表 —— 兩份會分岔，而分岔的那天是「頁面說過了，壓片說沒過」。
SUM_CHECKS = {
    "over": over_limit,
    "even": spread_even,
    "still_enough": still_moving,
    "clip_pages": clip_pages_within,
}


# 門按**管什麼**分族。跟 `GATES` 裡那個「誰的責任」是兩條軸：
#
#     kind    什麼時候才查得到（script／join／frame／sequence）
#     family  管的是同一件事的哪一面     ← 這裡
#
# 為什麼要第二條軸：二十一道平鋪在一起，看不出**哪幾道是互相咬住的**。
# 2026-09-20 追一個問題追了很久 —— 「為什麼連續三張卡都配情境影片」——
# 答案是五道門的算術只留了那一條路，而那五道門在清單上散在各處。
#
# 分族寫成資料不是文件，因為文件會過期而這個不會：底下那個檢查要求
# **每一道門都剛好屬於一族**，加了新門而忘了分族，`checkpy.sh` 會叫。
GATE_FAMILIES: list[tuple[str, str, tuple[str, ...]]] = [
    ("鏡頭的配比與相鄰",
     "四種鏡頭各佔多少、誰跟誰排在一起。**這五道是互相咬住的**："
     "情境影片不算進「借來的」也不算進「會動的」，所以 `cardrun` 要三張卡"
     "的底動起來時，配照片會把 `still_enough` 的分母撐大、配情境影片五個"
     "數字都不動 —— 模型因此只有一條路可走，而它挑的時候看不到畫面。"
     "`clip_pages` 是影片段數的上限，到了上限 `still_enough` 也算過。",
     ("samey", "cardrun", "cardbound", "even", "still_enough", "clip_pages")),
    ("素材還能不能用",
     "指著的那個檔案在不在、是不是這個題目的、後來有沒有被判掉。"
     "這一族的錯共同的形狀是：檔案還在、每一道門都過，只有打開片子才看得到。",
     ("unpicked", "unchecked", "stand_in", "cropped", "extras_lost")),
    ("出處與版權",
     "每一句的話是誰說的，以及借來的畫面有沒有把出處燒上去。",
     ("unsourced", "uncredited", "unrooted")),
    ("字看不看得到、聽不聽得完",
     "字幕會不會被切掉、台詞填不填得滿鏡頭、整支片有沒有超長、"
     "說明那一行有沒有拿去重複台詞、唸出來的還是不是那一句台詞。",
     ("clipped", "hollow", "over", "echoed", "misread", "resaid", "spelled")),
    ("卡片畫不畫得出來",
     "每一種卡要哪幾個欄位。少一格不會報錯，它會畫成一張缺一塊的卡。",
     ("undrawn", "card_wrong")),
    ("整篇的形狀",
     "起承轉合四個角色都在、核心詞前三句就出現、結尾那一句對得上、全篇繁體。",
     ("shapeless", "late_key", "unsigned", "simplified", "tiny")),
    ("點進來之前",
     "縮圖。片子裡的每一道門擋的都是「點進來之後」的事 —— 而封面是唯一在"
     "那之前有人看得到的一格，出事的樣子是這支片沒有人點，然後沒有人知道"
     "為什麼。",
     ("cover_bad",)),
    ("兩版之間",
     "英文版跟中文版共用骨架和畫面，而母片改了它不會跟著改。",
     ("stale",)),
]


def family_of(key: str) -> str:
    """這一道門屬於哪一族。沒分族的回空字串 —— 而那是 `checkpy.sh` 會擋的。"""
    for name, _, keys in GATE_FAMILIES:
        if key in keys:
            return name
    return ""


def unfamilied() -> list[str]:
    """沒被分進任何一族的門，以及被分進兩族的。

    **一道新門忘了分族，在畫面上看不出來** —— 它只是不出現在任何一組底下，
    而那一頁本來就有很多組。所以這件事要算得出來，`checkpy.sh` 才擋得住。
    """
    every = [one[0] for one in GATES] + [one[0] for one in SUMS]
    listed = [key for _, _, keys in GATE_FAMILIES for key in keys]
    lost = [key for key in every if key not in listed]
    twice = [key for key in listed if listed.count(key) > 1]
    gone = [key for key in listed if key not in every]
    return sorted(set(lost + twice + gone))


def _slowed(script: dict[str, Any], lines: list[dict[str, Any]],
            which: str | None) -> list[dict[str, Any]]:
    """哪幾句實拍被拉長了，因此影片會被放慢。見 `measure()` 裡的說明。"""
    topic = str(script.get("topic") or "")
    if not topic or not any(line.get("clip") for line in lines):
        return []
    out = []
    for index, line in enumerate(lines, start=1):
        if not line.get("clip"):
            continue
        cut = clip_of(topic, line)
        span = float((cut or {}).get("seconds") or 0)
        shot = line_seconds(line, index == len(lines), which, topic)
        if span > 0 and shot > span + 0.05:
            out.append({"line": index, "clip": str(line["clip"]),
                        "片段": round(span, 2), "鏡頭": round(shot, 2),
                        "速度": f"{span / shot:.0%}",
                        "say": str(line.get("say") or "")[:24]})
    return out


def arithmetic(script: dict[str, Any]) -> dict[str, Any]:
    """The script's own arithmetic: length, shares, and whether it fits. **No gates.**

    `measure()` 是這一支加上二十幾道門。拆開的理由是速度（2026-10-04）：文案清單、
    題目頁只要秒數、字數、幾句、幾句沒來源 —— 全在這裡；而門那一半（每一份文案
    要重讀情境影片庫、排一次結尾卡、重組素材表）佔 `measure()` 九成的時間，
    53 份文案跑一遍 17 秒，而清單從頭到尾一道門的結果都沒印。門等到**點開那一份**
    才跑（`measure()`），而且有快取。
    """
    from core import intro as intro_module
    from core import language as language_module
    which = language_module.of_script(script)
    # 實拍句的長度要現查那一段現在多長，所以這裡要知道題目。見
    # `line_seconds()`：切點是可以調的，而存下來的秒數不會跟著變。
    topic = str(script.get("topic") or "") or None
    lines = script.get("lines") or []
    clock = 0.0
    laid = []
    for index, line in enumerate(lines):
        last = index == len(lines) - 1
        span = line_seconds(line, last, which, topic)
        laid.append({**line, "at": round(clock, 2), "seconds": round(span, 2),
                     # 這一句在**成片裡**從第幾秒開始。`at` 是口說稿的時間軸，
                     # 從 0 起算；成片前面還有 `length.intro_seconds` 秒的開場
                     # （`rules.json` 自己寫著「limit_seconds 是口說稿的長度，
                     # 不是成片的長度」）。
                     #
                     # 2026-09-27：拿 `at` 去對成片的地方有兩個，兩個都錯了
                     # 2.4 秒 —— 文案頁的「對照看」點第 N 列會落在第 N−1 句，
                     # 而接觸表說它截在「每個鏡頭 90% 處、過了進場」，實際截在
                     # 27–60%，最短那一句還在進場動畫裡。
                     #
                     # **兩邊各加一次 2.4 就會有一邊忘記**，所以算在這裡一次。
                     "film_at": round(clock + intro_module.seconds(script.get("language"), script), 2),
                     "characters": spoken_length(line.get("say", "")),
                     # 說明那一行幾個字。**算在這裡，不讓網頁自己數** ——
                     # 網頁那把尺要拿它判「這一句停夠久了沒」，而字怎麼數
                     # （空白、標點算不算）有一份就好。
                     "gist_chars": spoken_length(line.get("gist", ""))})
        clock += span
    said = sum(item["characters"] for item in laid)
    # 超出自己預算的句子。**容許超寫是明說的決定**（使用者 2026-09-15：
    # 「我們就容許 line 多寫」），所以這不是一道門，不會擋下任何東西。
    #
    # 但它要看得見。`spine` 分的秒數是預算，`lines` 照預算寫字 —— 超寫而
    # 沒有人知道的話，那套預算會安靜地停止有意義，而片長每次都自己往上長
    # 一點。上一輪十份文案全部超長，正是這樣來的。
    from core import language as language_module
    which = language_module.of_script(script)
    overspent = [{"line": index, "budget": round(float(line["seconds"]), 2),
                  "needs": pace_seconds(line, index == len(lines), which),
                  "say": str(line.get("say") or "")[:24]}
                 for index, line in enumerate(lines, start=1)
                 if line.get("seconds")
                 and pace_seconds(line, index == len(lines), which)
                 > float(line["seconds"]) + 0.01]
    # 實拍句被放慢了幾成。**跟 `overspent` 同一個形狀，同一個理由。**
    #
    # 超寫是明說的容許（取大的那個，讓成品能看），而那個決定的前提是「鏡頭
    # 多停一下是免費的」—— 對卡片和照片成立，對實拍不成立：多給的那一點時間
    # 會把影片放慢（`shorts.clip_cut()` 的 `rate = min(1.0, span / seconds)`），
    # 而講話變慢是聽得出來的。
    #
    # 不擋。放慢到幾成該擋還沒有量過，而憑感覺填一個數字比沒有數字更糟 ——
    # 先讓它看得見，等有片子可以聽再決定。
    slowed = _slowed(script, lines, which)
    # A line that states a fact and names no source is the fault worth catching
    # early: by the time it is spoken aloud nobody checks it again. A line
    # marked 觀點 is ours and needs no source -- that is the difference between
    # an unsupported claim and an opinion, and the page should not confuse them.
    unsourced = [item["at"] for item in laid
                 if item.get("say") and not item.get("from")]
    opinion = sum(1 for item in laid if item.get("from") == "觀點")

    # Borrowed footage is what decides whether the video reads as ours, and it
    # has a shape as well as a size: 25% is fine spread across the running
    # time and looks like evidence; the same 25% in one lump looks like a clip
    # with commentary bolted on. So both are measured.
    lifted = [item for item in laid if is_real(item.get("show"))]
    borrowed = sum(item["seconds"] for item in lifted)
    # 一句算給它**在畫面上出現過的每一段**，不是只算給它開始的那一段。
    #
    # 本來是 `thirds[int(at / clock * 3)] += 1` —— 一句跨在界線上的實拍，
    # 整句算給前面那一段，後面那一段記 0，儘管它的畫面正在那裡播。
    # T2-D8 就是這樣被擋的：第 11 句（實拍）起於 37.9s，界線在 38.45s，
    # **差 0.55 秒**，而它一路播到 41.7s —— 後三分之一的開頭 3.25 秒都是
    # 這一段影片，門卻報「結尾整段沒有實拍」。
    #
    # 這不是放寬，是照字面實作：這條規則說的是「每一段都要有實拍撐著」，
    # 而「撐著」問的是那一刻畫面上有什麼。只看起點是一行算式的簡化，
    # 程式裡從來沒有註解說那是刻意的。
    #
    # 代價說清楚：一句夠長的實拍可以自己涵蓋兩段甚至三段（58 秒的片放一段
    # 20 秒的影片段落在中間，三段全中）。使用者 2026-09-16 明說接受 ——
    # 這條規則要的是「每一段都有」，不是「分得夠散」。
    thirds = [0, 0, 0]
    for item in lifted:
        head, tail = item["at"], item["at"] + item["seconds"]
        for part in range(3):
            edge, stop = clock / 3 * part, clock / 3 * (part + 1)
            if head < stop and tail > edge:
                thirds[part] += 1
    moving = sum(item["seconds"] for item in lifted if is_clip(item))
    most = rules_module.of(script, "borrowed.most", REAL_MOST)
    least = rules_module.of(script, "borrowed.clip_least", CLIP_LEAST)
    # 影片最多幾段：頁數 × `borrowed.clip_pages_most`，無條件捨去，至少一段（`clip_pages` 門）。
    clip_pages = sum(1 for item in laid if is_clip(item))
    clip_pages_most = clip_cap(len(laid), script)
    limit = limit_of(script)
    # **語言要跟著量測的結果走。**
    #
    # `measure()` 回的是一份新字典，而它本來沒有帶 `language` —— 於是任何
    # 拿 `measured` 去問「這是哪一種語言」的地方，英文版都會被當成中文
    # （`language.of_script()` 找不到就回預設）。2026-09-21 為卡片座標加語言
    # 覆蓋的時候踩到：`_draw_cards()` 和 `card_spec()` 收的就是 `measured`。
    #
    # 這是這個專案的老形狀：同一件事實裝在兩個字典裡，其中一個少一格。
    out = {"lines": laid, "language": script.get("language"),
           "seconds": round(clock, 2), "characters": said,
            "over": round(max(0.0, clock - limit), 2), "limit": limit,
            # 超寫的那幾句，和它們讓整支片多長了幾秒。不是門，是數字。
            "overspent": overspent,
            "overspent_seconds": round(
                sum(one["needs"] - one["budget"] for one in overspent), 2),
            "slowed": slowed,
            "unsourced": unsourced,
            "opinion": opinion,
            "borrowed": round(borrowed, 2),
            "borrowed_share": round(borrowed / clock * 100) if clock else 0,
            "spread": thirds,
            "even": all(thirds) and borrowed <= clock * most,
            "clip_seconds": round(moving, 2),
            "clip_share": round(moving / borrowed * 100) if borrowed else 0,
            # 情境影片：會動，但不算實拍。單獨報，因為它兩邊都不屬於 ——
            # 加進實拍會讓那條下限可以用天氣填滿，加進卡片會讓「一片字」
            # 的警訊消失。不報的話它就是一個沒有人看得見的第三塊。
            "stock_seconds": round(sum(item["seconds"] for item in laid
                                       if is_stock(item)), 2),
            "stock_share": round(sum(item["seconds"] for item in laid
                                     if is_stock(item)) / clock * 100)
                           if clock else 0,
            "moving_share": round(sum(item["seconds"] for item in laid
                                      if moves(item)) / clock * 100)
                            if clock else 0,
            # 卡片佔比。**算在這裡，不讓網頁寫 `100 − 實拍`** —— 那個減法把
            # 情境影片算進了「自製」，於是同一支片在畫面上是 47%、在這裡是
            # 42%，而兩個數字都叫自製。三類各自算，加起來才是 100。
            "card_share": round(sum(item["seconds"] for item in laid
                                    if drawn(item)) / clock * 100)
                          if clock else 0,
            # 兩個過關條件（使用者 2026-10-02）：會動的夠一半，或影片段數已經到上限
            # （`clip_pages_most`）—— 段數被上限壓住的題目，不能再被下限擋。
            # 影片佔**總長**的比例（`borrowed.least × borrowed.clip_least`，25%），不是佔「影片＋照片」的比例
            # —— 使用者定的是「實拍時間超過 25%，或到達最高 clip 數」。
            "still_enough": (moving >= clock * float(rules_module.of(script, "borrowed.least", REAL_LEAST)) * least
                             or clip_pages >= clip_pages_most),
            "clip_pages": clip_pages,
            "clip_pages_most": clip_pages_most,
            # 門的名字，給讀的人用。網頁本來自己寫死一份十二個字串的清單來
            # 數「幾處不合格」—— 加第十三道門的時候它不會動，而畫面上看起來
            # 就是「全過」。清單只留一份，就是 GATES。
            "gates": [key for key, *_ in GATES],
            "house": rules_module.house(script.get("format")).get("name", ""),
            "roles": roles_of(script),
            "borrowed_most": most,
            "borrowed_least": rules_module.of(script, "borrowed.least",
                                              REAL_LEAST)}
    # 真的超長，還是只是進位超長。門檻在 SLACK_SECONDS，一個地方。網頁本來
    # 自己判斷 over > 0，於是把一支已經出片的 90.01 秒說成太長，而壓片那邊
    # 早就收下了。
    out["too_long"] = runs_over(out)
    return out


# `measure()` 的快取：文案內容的雜湊 → (它依賴的檔案的戳記, 結果)。
# 只留最近的幾百份 —— 清單上五十幾份、每份兩三個語言，夠用；再多就是舊版本。
_MEASURED: dict[str, tuple[tuple, dict[str, Any]]] = {}
_MEASURED_MOST = 400


def _depends_on(script: dict[str, Any]) -> tuple:
    """`measure()` 的結果除了文案本身還看哪些檔案：每一個的 (mtime, 大小)。

    任何一個變了就重算。列在這裡的是門會去讀的東西：門檻（rules／theme／片型／語言）、
    題目檔（照片能不能用、事實）、段落檔（切點）、情境影片庫（被判掉了沒）、
    背景圖池（`stand_in`）、卡片的開關表（`tiny` 問哪一支畫法）。照片檔本身不列 ——
    它們只在題目檔改寫的時候換（`topic.replace_images()`）。
    """
    from core import broll as broll_module
    from core import passages as passages_module
    from core import topic as topic_module
    topic = str(script.get("topic") or "")
    paths = [rules_module.RULES, rules_module.THEME, broll_module.BOOK,
             ROOT / "assets" / "cards.json", ROOT / "assets" / "backgrounds.json"]
    paths += sorted(rules_module.FORMATS.glob("*.json")) if rules_module.FORMATS.is_dir() else []
    paths += sorted((ROOT / "assets" / "languages").glob("*.json"))
    if topic:
        try:
            paths.append(topic_module.path_for(topic))
        except ValueError:
            pass
        paths.append(passages_module.path_for(topic))

    def stamp(path: Path) -> tuple:
        try:
            got = path.stat()
            return (got.st_mtime_ns, got.st_size)
        except OSError:
            return (0, 0)
    return tuple(stamp(one) for one in paths)


def measure(script: dict[str, Any]) -> dict[str, Any]:
    """`arithmetic()` 加上每一道門。**有快取**：同一份內容、依賴的檔案都沒變，就回上次的。

    回的是一份**新的拷貝** —— `_draw_cards()` 會就地往 `measured["lines"]` 寫畫好的
    路徑，拿共用的那一份出去會把快取弄髒。
    """
    import copy
    key = hashlib.sha1(json.dumps(script, ensure_ascii=False, sort_keys=True,
                                  default=str).encode("utf-8")).hexdigest()
    stamps = _depends_on(script)
    known = _MEASURED.get(key)
    if known and known[0] == stamps:
        return copy.deepcopy(known[1])
    out = arithmetic(script)
    # **而這份字典還是手寫的**，所以加進 `GATES` 卻忘了在這裡算的那一道，會列在
    # 清單上、永遠回 0 處 —— 比沒有門更糟，因為畫面上看起來它在守。2026-09-20
    # 我加 `tiny`／`echoed` 就正好犯了一次：直接叫函式會叫，`measure()` 說全過。
    # `checkpy.sh` 現在擋這件事。
    out.update({
        "unpicked": missing_pictures(script),
        "unchecked": unchecked(script),
        "stand_in": stand_in(script),
        "cropped": cropped(script),
        "undrawn": undrawn(script),
        "uncredited": uncredited(script, *gathered(script)),
        "samey": samey(script),
        "unsigned": unsigned(script),
        "simplified": simplified(script),
        "card_wrong": card_wrong(script),
        "extras_lost": extras_lost(script),
        "cover_bad": cover_bad(script),
        "unrooted": unrooted(script),
        "cardrun": cardrun(script),
        "clipped": clipped(script),
        "tiny": tiny(script),
        "echoed": echoed(script),
        "resaid": resaid(script),
        "misread": misread(script),
        "spelled": spelled(script),
        "late_key": late_key(script),
    })
    out["cardbound"] = cardbound(out)
    out["shapeless"] = structure(script, out)
    out["rights"] = rights(script, gathered(script)[0], out)
    if len(_MEASURED) >= _MEASURED_MOST:
        _MEASURED.pop(next(iter(_MEASURED)))
    _MEASURED[key] = (stamps, out)
    return copy.deepcopy(out)


PER_ROW = rules_module.at("caption.per_row", 13)
MOST_ROWS = rules_module.at("caption.most_rows", 3)


def _chunks(text: str) -> list[str]:
    """The pieces a line may be broken between.

    A run of Latin letters or digits is one piece -- "AI" and "7.1%" read as
    words and splitting them is worse than a ragged edge. Punctuation joins
    the piece before it, so a row never opens with a comma or a closing
    bracket stranded on its own.
    """
    pieces: list[str] = []
    run = ""
    for ch in text:
        # 不是只認 ASCII：德文的 ä ö ü ß 也是字母（`cards._latin()` 同一個錯，2026-10-03）。
        if (ch.isalnum() and ord(ch) < 0x2E80) or ch in ".%$-":
            run += ch
            continue
        if run:
            pieces.append(run)
            run = ""
        if ch in "，。、？！：；」』…％" and pieces:
            pieces[-1] += ch          # closers stay with what they close
        elif ch.strip():
            pieces.append(ch)
        elif pieces:
            pieces[-1] += ch          # a space belongs to the word before it
    if run:
        pieces.append(run)
    return pieces


def _fill(text: str, per: int) -> list[str]:
    """Greedily pack chunks into rows no wider than `per`."""
    rows: list[str] = []
    row = ""
    for piece in _chunks(text):
        if row and len(row) + len(piece) > per:
            rows.append(row)
            row = piece
        else:
            row += piece
        # A row that closes on punctuation is a good place to stop, so long as
        # it is not so short that the next one is left carrying everything.
        if row and row[-1] in "。？！" and len(row) >= per - 5:
            rows.append(row)
            row = ""
    if row:
        rows.append(row)
    return rows


def wrap(text: str, per: int | None = None, most: int | None = None) -> list[str]:
    """Break a caption into rows that fit the frame.

    Breaking only at punctuation is not enough, and the failure is invisible
    until it is burned in: a sentence whose first comma falls before the limit
    never breaks there, so the whole line runs on and is drawn off both edges
    of the frame. Width decides where a row ends; the chunks decide where it
    may end.

    ## 分行是平均的，不是填滿一行才換

    貪心填滿會把二十個字排成 13 + 7 —— 第一行貼著畫面兩邊、第二行只有半截，
    而兩行的視覺重量差一倍。台詞放寬到一行以上之後這是每一句都會發生的事，
    不是偶爾：14 到 25 個字全部頭重腳輕。

    所以先用行寬算出**要幾行**，再從「平均寬度」到「滿寬」之間挑一個排得
    最好看的。20 個字 → 10 + 10，26 個字 → 13 + 13，13 個字還是一行。行寬
    本身沒有被改小 —— `caption.per_row` 仍然是「一行放得下幾個字」那個物理
    事實，這裡只是在那個上限底下挑斷點。

    ## 標點優先於平均

    只求平均會把詞斷開：「那些防線其實都沒失靈，被關掉的是信任」平均成
    9 + 9 是 `…都沒失／靈，被…`，而逗號就在旁邊。中文沒有空白可以斷，
    唯一看得見的邊界就是標點，所以先挑「每一行都收在標點上」的那些排法，
    在它們之間才比平均；一個都沒有才退回最平均的那個。

    平均之後仍然可能超過 `most` 行（字太多），那就照舊截斷 —— 截斷是
    `caption.most_chars` 該擋的事，不是分行該補救的。
    """
    per = per or rules_module.at("caption.per_row", PER_ROW)
    most = most or rules_module.at("caption.most_rows", MOST_ROWS)
    rows = _fill(text, per)
    if len(rows) < 2:
        return rows[:most] or [text[:per]]
    even = -(-len(text) // len(rows))              # 無條件進位：寧可寬一格
    best = rows
    mark = "，。、？！：；」』…"
    def score(some: list[str]) -> tuple[int, int]:
        # 收在標點上的優先（0 勝過 1），同分再比最長跟最短差幾個字。
        clean = all(one and one[-1] in mark for one in some[:-1])
        return (0 if clean else 1,
                max(map(len, some)) - min(map(len, some)))
    for wide in range(even, per + 1):
        # 行數變多就是塞不下，那個排法比原本更差，不參加比較。
        if len(spread := _fill(text, wide)) <= len(rows) \
                and score(spread) < score(best):
            best = spread
    return best[:most] or [text[:per]]


def missing_pictures(script: dict[str, Any]) -> list[dict[str, Any]]:
    """Lines that call for a photograph and do not name one this topic gathered.

    A line used to say 真實：變電所 and the file was chosen days later, while
    building. That splits one decision in two: the writer never saw what was
    available, and whoever picked the file never knew why the line wanted it.
    So a line that is not drawn names its picture, and the page shows it.

    Existing on disk is not enough, and the difference matters more the less a
    person is involved. Three times I named a picture from memory and twice it
    belonged to a different topic -- files that exist, so this check passed
    them, and only the credit and the caption showed anything was wrong.
    Writing scripts in Python I can be handed a dictionary of this topic's
    pictures and be unable to mistype one; a model returning JSON writes the
    path itself, and would sail straight through. So the check is now that the
    file is one of this topic's own.
    """
    pictures, _footage = gathered(script)
    lack = []
    from core import broll as broll_module
    from core import stock as stock_module
    pool = None
    for index, line in enumerate(script.get("lines") or [], start=1):
        note = {"line": index, "say": line.get("say", ""),
                "show": line.get("show", "")}
        # 卡片自己的背景圖，跟這句話本身用什麼鏡頭無關（卡片句的 `show`
        # 一定不是實拍，走不進下面任何一個分支），所以獨立檢查一次。
        card = line.get("card")
        bg = card.get("bg") if isinstance(card, dict) else None
        if bg:
            if not (ROOT / bg).is_file():
                lack.append({**note, "why": f"卡片背景找不到 {bg}"})
            elif pictures and bg not in pictures:
                lack.append({**note, "why": f"卡片背景 {bg} 不是這個題目收的圖"})
            elif (kind := stock_module.mislabeled(ROOT / bg)):
                lack.append({**note, "why": f"卡片背景 {bg} 檔名是 jpg，"
                                            f"內容是 {kind} —— ffmpeg 讀不了"})
        # 情境影片不是實拍，所以它走不進下面那個迴圈 —— 但它一樣是「指著
        # 一個檔案」，一樣會指到不存在的地方。少了這一段，寫錯的編號會一路
        # 到壓片才炸，而那是四分鐘之後的事。
        # 問的是 `stock` 那一欄有沒有 V 編號，不是 `show` 寫了什麼。本來這裡
        # 問「宣告是不是情境」，那樣還能報出「沒指定情境影片」；改成問編號
        # 之後那一句話就不可能出現了 —— 一句宣告了情境卻沒填編號的，會掉到
        # 底下被 `undrawn` 報成「沒說這張卡怎麼畫」。擋得住，但訊息指錯方向。
        # 那種資料 95 句實測 0 句，而 prompt 要求的正好相反。
        if is_stock(line):
            # 存的是主鍵（V7），檔案現查 —— 以前存的是 {"file": …}。
            key = str(line.get("stock") or "")
            spot = file_of(script.get("topic", ""), key)
            if not spot or not (ROOT / spot).is_file():
                lack.append({**note, "why": f"找不到 {key} 的檔案"})
            else:
                if pool is None:
                    pool = {one["file"] for one in broll_module.kept()}
                if pool and spot not in pool:
                    lack.append({**note, "why": f"{spot} 不在情境影片的池子裡"})
            continue
        if not is_real(line.get("show")):
            continue
        if is_clip(line):
            resolved = clip_of(script.get("topic", ""), line)
            if resolved is None:
                lack.append({**note, "why": f"{line['clip']} 不在候選段落裡"
                                            "（這個題目被重切過，段數變了）"})
            # 剪好的檔案不用先在：段落用到才剪（壓片時 `passages.ensure()`）。
            # 要在的是**原片** —— 原片不見了，那一段就剪不出來。
            elif not (ROOT / str(resolved.get("file") or "_")).is_file():
                lack.append({**note, "why": f"{line['clip']} 的原片不見了"
                                            f"（{resolved.get('file')}）"})
            continue
        pic = line.get("pic")
        if not pic:
            lack.append({**note, "why": "沒指定圖片"})
        elif pictures and pic not in pictures:
            lack.append({**note, "why": f"{pic} 不是這個題目收的圖"})
        # 存的是主鍵，檔案要現查。以前這裡是 `(ROOT / pic).is_file()` ——
        # 那時候 pic 就是路徑本身。
        elif not (found := file_of(script.get("topic", ""), pic)) \
                or not (ROOT / found).is_file():
            lack.append({**note, "why": f"找不到 {pic} 的檔案"})
        # 檔案在，內容也要對。新聞照照網址存成 .jpg，而網站給的常是 WebP／
        # AVIF／PNG：PIL 全打得開，每一道看圖的門都過，ffmpeg 壓到那一格才炸
        # （2026-09-21，2654 張裡 142 張）。`stock.fetch()` 落地時已經轉成真的
        # JPEG；這裡擋的是繞過它進來的（手放的、舊的）。
        elif (kind := stock_module.mislabeled(ROOT / found)):
            lack.append({**note, "why": f"{pic} 檔名是 jpg，內容是 {kind}"
                                        " —— ffmpeg 讀不了"})
    return lack


def stand_in(script: dict[str, Any]) -> list[dict[str, Any]]:
    """卡片底用了圖庫裡**有人**的照片。

    2026-09-21 D17（人物那一種講法）：「她叫 Josie」底下是
    `paramedic in uniform portrait`，「開除 Martin Rolfe」底下是
    `airline executive in suit portrait` —— 模型照字面找了一個像的人。
    圖庫的臉是陌生人的臉，配上真人的名字，觀眾會當成本人；那跟編一個人
    出來是同一件事，只是用照片編。而每一道門都過：檔案在、是圖庫收的、
    寬度也對。

    只看圖庫（`bg_search` 解出來的共用池）：題目自己收的照片是這件事的
    照片，裡面的人就是當事人。判「有沒有人」用 Pexels 的標註和搜尋詞
    （`backgrounds.shows_person()`），不看像素 —— 標註是圖庫自己寫的，
    比我們猜得準。不分卡上有沒有名字：一張新聞短片裡的陌生人臉，觀眾
    一律會問「這是誰」。
    """
    from core import backgrounds as backgrounds_module
    rows = {one["file"]: one
            for one in (backgrounds_module.pool().get("images") or {}).values()}
    faults = []
    for index, line in enumerate(script.get("lines") or [], start=1):
        card = line.get("card")
        bg = card.get("bg") if isinstance(card, dict) else None
        found = rows.get(str(bg or ""))
        if not found:
            continue                      # 不是圖庫的，或沒有底
        if backgrounds_module.shows_person(str(found.get("caption") or ""),
                                           str(found.get("term") or "")):
            faults.append({
                "line": index, "say": line.get("say", ""),
                "why": f"第 {index} 句的卡片底是圖庫裡有人的照片"
                       f"（{found.get('term')}）—— 陌生人的臉會被當成當事人，"
                       f"換一個講場所或物件的 bg_search，或不放底"})
    return faults


def cropped(script: dict[str, Any]) -> list[dict[str, Any]]:
    """News frames cropped to the tall frame, which throws their content away.

    A photograph put into 9:16 has to lose something, and `fill` loses two
    thirds of the width. For a stock photograph that is usually fine -- the
    subject is in the middle and the edges are sky. For a frame lifted from a
    broadcast it never is: what a news frame is *for* is the words on it, and
    the words are the chyron along the bottom, the network mark in the corner,
    the labels on the chart. All of them are at the edges.

    Found by looking. A line said 「展板上寫讓五大湖更偉大」 over a frame of
    the signing, and the crop left `…kes Even Greater` hanging off the left
    edge -- the sentence the caption claimed was on screen was not on screen.
    Every gate passed: the file existed, it belonged to this topic, `seen` was
    ticked. Nothing in the program was looking at what survived the crop.

    This does not check that the picture matches the line -- nothing can. It
    checks the one case where the crop is guaranteed to destroy the reason the
    picture was chosen, which is narrow enough to be a gate rather than a
    warning nobody reads.
    """
    pictures, _ = gathered(script)
    default = rules_module.look("still_fit.default", "blur")
    wrong = []
    for index, line in enumerate(script.get("lines") or [], start=1):
        pic = line.get("pic")
        if not pic or (line.get("fit") or default) != "fill":
            continue
        if (pictures.get(pic) or {}).get("kind") != "frame":
            continue
        wrong.append({"line": index, "say": line.get("say", ""),
                      "show": line.get("show", ""),
                      "why": "新聞畫格用 fill 會把台標、下標和圖表標籤裁掉，"
                             "改用 ground 或 blur"})
    return wrong


def unchecked(script: dict[str, Any]) -> list[dict[str, Any]]:
    """Lines pointing at a picture that is not usable any more.

    It began as a different question. `missing_pictures` passes a line that
    names a file which exists, and both of those were true of a photograph
    labelled 示意：帳單特寫 that showed a fuse box on a wall: it was chosen
    from the search term `electricity bill`, and Pexels matches word by word,
    so `bill` found `billing` in a caption about an electricity meter. Nobody
    opened it. So a line carried `seen` -- a claim by whoever wrote it -- and
    until the claim was there the line was listed here.

    That claim is gone (2026-09-15) and so is the question. Nobody chooses a
    picture from a list any more without the list having filtered it: the model
    gets `brief.sheet()` and a person gets `/api/script/<name>`, and both drop
    everything `topic.usable()` refuses. Every picture in a script was usable
    at the moment it was picked. Asking again whether somebody looked would be
    asking a question the pile already answered.

    So it asks the one thing the two lists cannot answer, which is whether
    their answer still holds at the moment the film is built:

        繞過清單的第四條路   補圖那條路（`/api/topic/images`）once wrote
                             `seen: True` itself and skipped the judging
                             entirely. Nothing said a word. A filter is code
                             and code grows a fourth caller
        挑完之後才變的       `frames.judge(again=True)` can flip `useful` to
                             False, and a person can `vetoed` a picture from
                             the materials page, days after the script named it

    Both are the shape this project fears most: the file is there, the build
    succeeds, and the only evidence is a picture on screen that somebody had
    already thrown away.

    **The condition itself lives in `topic.usable()`, never here.** Two fields
    say a picture is out (`useful: False` from the model, `vetoed` from a
    person) and this was the fourth place asking; it asked only about `None`,
    so the two that matter both sailed through.
    """
    from core import topic as topic_module

    def unfit(one: dict[str, Any] | None) -> bool:
        # 查不到的不在這裡報。`missing_pictures` 已經說了「不是這個題目收的
        # 圖」，而同一個毛病報兩則會讓人以為是兩件事。
        return one is not None and not topic_module.usable(one)

    def why(one: dict[str, Any], what: str) -> str:
        # 三種不能用分別怎麼講，也在 `topic` 那邊 —— 這裡自己拆一次的話，
        # 就又是一份會跟 `usable()` 分岔的條件。
        return f"{what}{topic_module.why_unusable(one)}"

    # 情境影片也會被退休 —— `/broll` 上按「不要」，而那可能發生在文案寫完
    # 好幾天之後（2026-09-20：三支招牌太清楚的被判掉，而一支片的第 10 句
    # 還指著其中一支）。檔案還在、編號還在、每一道門都過，成片照樣用它。
    #
    # **跟照片同一個形狀，所以放同一道門。** 條件問 `keep`，因為那是
    # `broll.kept()` 唯一在看的東西 —— 這裡自己寫一份就會分岔。
    from core import broll as broll_module
    try:
        stock = {str(one.get("pk")): one
                 for one in (broll_module.library().get("clips") or [])}
    except Exception:                                             # noqa: BLE001
        stock = {}

    def stock_gone(code: str) -> str:
        one = stock.get(code)
        if one is None:
            return f"情境影片 {code} 在池子裡查不到了"
        if not one.get("keep"):
            return f"情境影片 {code}（{one.get('term', '')}）已經被判掉了"
        if not one.get("there"):
            return f"情境影片 {code} 的檔案不見了"
        return ""

    pictures, _ = gathered(script)
    out = []
    for index, line in enumerate(script.get("lines") or [], start=1):
        note = {"line": index, "say": line.get("say", ""),
                "show": line.get("show", "")}
        card = line.get("card")
        bg = card.get("bg") if isinstance(card, dict) else None
        if bg and unfit(held := pictures.get(str(bg))):
            out.append({**note, "why": why(held, "卡片背景這張圖")})
        for code in (str((card or {}).get("bg_stock") or "") if isinstance(card, dict) else "",
                     str(line.get("stock") or "")):
            if code and (said := stock_gone(code)):
                out.append({**note, "why": said})
        if not is_real(line.get("show")):
            continue
        # 段落走不進來。它不是圖 —— 沒有 `pic`，在 `pictures` 裡查不到任何
        # 東西，而這裡本來寫 `or is_clip(line)`（第一版問的是句子身上的
        # `seen`，段落句自己有一個）。主體從句子換成圖之後那一行還留著，
        # 於是每一句影片段落都拿空字串去查照片清單，查不到，全部被擋。
        if not line.get("pic"):
            continue                      # already reported as unpicked
        if unfit(held := pictures.get(str(line.get("pic")))):
            out.append({**note, "why": why(held, "這張圖")})
    return out


# What we may do with each shot, which is not the same question as where it
# came from. Ordered by how much trouble it can cause.
FREE = "free"        # public domain or a licence asking for nothing
CREDIT = "credit"    # CC BY / BY-SA: the author has to appear on screen
CLAIMED = "claimed"  # somebody else's copyright, used as quotation
OURS = "ours"        # we drew it

RIGHTS = {OURS: "自製", FREE: "免標示", CREDIT: "要標示", CLAIMED: "有版權"}


def rights_of(line: dict[str, Any], source: dict[str, Any] | None) -> str:
    """Which of those four this line's picture is.

    A frame lifted from a broadcast is as much somebody else's copyright as
    the moving version of it -- freezing a picture does not make it ours -- so
    stills cut from the topic's own videos land in the same bucket as clips.
    That is easy to forget precisely because the file looks like a photograph
    by the time it reaches the script.

    **問的是「這是誰的東西」，而那不是「是不是這件事的畫面」。** 這一行本來
    寫 `if not is_real(...): return OURS` —— 於是情境影片（Pexels 的空景）
    被算成我們畫的，而這張表印在版權歸屬那一格上。T2-D8 的「自製 47%」裡
    有 5% 是別人的檔案。授權沒問題，所以永遠不會出事；它只是在說一件
    不是事實的事，而版權表是最不該說假話的地方。
    """
    if is_stock(line):
        # 情境影片：Pexels 的免費授權素材。不是我們畫的，也不必標示。
        return FREE
    if drawn(line):
        return OURS
    if not is_real(line.get("show")):
        # 還沒挑畫面（`show` 是空的）。算成自製，跟以前一樣 —— 它還不是
        # 任何人的東西，而 `unpicked` 那道門管的就是它。
        return OURS
    if is_clip(line):
        return CLAIMED
    if not source:
        return CLAIMED                    # unknown provenance is not a defence
    if source.get("kind") == "frame":
        return CLAIMED
    return CREDIT if source.get("credit") else FREE


def rights(script: dict[str, Any], sources: dict[str, dict[str, Any]],
           measured: dict[str, Any] | None = None) -> dict[str, Any]:
    """How much of the running time we may do what with.

    The share that matters for a strike is not "borrowed" -- a stock
    photograph is borrowed and carries no risk at all. It is the share that
    somebody else owns, which on a video made of cards and quotations is a
    much smaller number and the only one worth watching.
    """
    measured = measured or measure(script)
    clock = measured["seconds"] or 1
    topic = script.get("topic", "")
    seconds = {key: 0.0 for key in RIGHTS}
    holders: dict[str, float] = {}
    for line in measured["lines"]:
        source = sources.get(line.get("pic") or "")
        kind = rights_of(line, source)
        seconds[kind] += line["seconds"]
        if kind == CLAIMED:
            # 一句的 clip 只存編號，它的台名不在 sources（那是照片的 join）
            # 裡 —— 要問 `clip_of()`，那份資料本來就在段落裡帶著出處。不問
            # 它的話會退到 `from`，那一欄寫的是「PBS NewsHour 第 25 秒」，
            # 秒數混進了台名，同一家會被算成好幾個持有人。
            if is_clip(line):
                who = (clip_of(topic, line) or {}).get("outlet") or line.get("from") or "?"
            else:
                who = (source or {}).get("outlet") or line.get("from") or "?"
            holders[who] = round(holders.get(who, 0.0) + line["seconds"], 2)
    return {
        "seconds": {key: round(value, 2) for key, value in seconds.items()},
        "share": {key: round(value / clock * 100) for key, value in seconds.items()},
        "holders": sorted(({"who": who, "seconds": secs,
                            "share": round(secs / clock * 100)}
                           for who, secs in holders.items()),
                          key=lambda one: -one["seconds"]),
        "labels": RIGHTS,
        # A quotation defence gets harder the more of the film is quotation and
        # the longer any single quotation runs. Neither number is a legal test
        # -- there is no percentage that makes it safe -- but they are the two
        # a reviewer looks at first, so they are the two shown.
        "longest": round(max((line["seconds"] for line in measured["lines"]
                              if rights_of(line, sources.get(line.get("pic") or ""))
                              == CLAIMED), default=0.0), 2),
    }


def undrawn(script: dict[str, Any]) -> list[dict[str, Any]]:
    """Drawn lines that say what they want and do not say how to draw it.

    The counterpart of `unpicked`. Seven tenths of the running time is cards,
    and for a long time every one of them existed only as a sentence in a
    `show` field -- 自製：一條線分岔成兩條 -- to be drawn by hand, later, by
    somebody reading that sentence. Which is the same split that put a fuse
    box under a line about a bill: the person who wrote it never saw it, and
    the person who drew it never knew why the line wanted it.
    """
    lack = []
    for index, line in enumerate(script.get("lines") or [], start=1):
        # 「不是實拍」曾經等於「是卡片」，而第四種鏡頭出現之後就不等於了。
        # 這一行本來寫 `if is_real(...) or line.get("card")` —— 加了情境影片
        # 之後，每一句情境都被判成「沒說這張卡怎麼畫」，而它根本不是卡片。
        # 把一個二分法留在三種東西的世界裡，就會這樣。
        if is_real(line.get("show")) or is_stock(line) or line.get("card"):
            continue
        # 這裡本來還有一行：宣告了「情境：」但沒填 V 編號的就放行，讓
        # `unpicked` 去報「沒指定情境影片」。2026-09-16 拿掉 —— 那種資料
        # 95 句實測 0 句，而 prompt 明文要求「只寫編號，不用寫 show」。
        # **代價寫在這裡**：真的出現的話，它會被報成「沒說這張卡怎麼畫」，
        # 而它不是卡片。擋得住，訊息會指錯地方。
        lack.append({"line": index, "say": line.get("say", ""),
                     "show": line.get("show", ""), "why": "沒說這張卡怎麼畫"})
    return lack


_BOTH_FORMS = set(rules_module.at("language.both_forms", "吃台岩游里托"))
# 一個字問過就記住 —— 見 `_is_simplified()`。
_SIMPLE_MEMO: dict[str, bool] = {}


def _is_simplified(char: str) -> bool:
    """Whether one character is written the mainland way.

    Two questions, because either alone is wrong. `t2s` leaves it alone: a
    traditional character would have been converted, so this is not one.
    `s2t` changes it: there is a traditional form it is not using. 的 passes
    the first and fails the second, which is right -- it is simply shared.
    """
    # 一個字的答案永遠一樣，所以記住它。`simplified` 那道門逐字問，
    # `/api/scripts` 一次呼叫問了 17,689 次、換算成 33,345 次 opencc 轉換，
    # 佔那一頁 0.95 秒 —— 而不同的字只有幾百個，其餘全是重複。
    global _SIMPLE_MEMO
    if (was := _SIMPLE_MEMO.get(char)) is not None:
        return was
    from opencc import OpenCC                            # slow import, rare use
    global _T2S, _S2T
    try:
        _T2S
    except NameError:
        _T2S, _S2T = OpenCC("t2s"), OpenCC("s2t")
    if char in _BOTH_FORMS:
        _SIMPLE_MEMO[char] = False
        return False
    got = _T2S.convert(char) == char and _S2T.convert(char) != char
    _SIMPLE_MEMO[char] = got
    return got


SIMPLIFIED_FIELDS = ("say", "show", "note")


def own_text_fields(line: dict[str, Any]) -> tuple[str, ...]:
    """這一句裡**我們寫的字**住在哪幾格 —— 換繁體、換全形標點、簡體門三個地方都問這一支。

    實拍那一句（`is_clip`）的 `show` 是**影片的原文**（日文、英文那一層），不是我們寫的：
    2026-10-01 T24 的日文原文被換繁體，「本当」→「本當」、「干せる」→「幹せる」，日文就錯了，
    而換過的紀錄（`traditionalised`）只寫著「干当」，看起來像正常的簡轉繁。
    門也不該拿它當簡體擋 —— 日文的漢字本來就跟簡體重疊。
    """
    return tuple(field for field in SIMPLIFIED_FIELDS if not (field == "show" and is_clip(line)))


def to_traditional(line: dict[str, Any]) -> list[dict[str, Any]]:
    """把一句裡會上畫面的欄位換成繁體，改的地方回報出來（就地改 `line`）。

    門擋得住簡體，但擋下來的代價是**整份文案重寫**：2026-09-08 那一輪
    AI 資料中心就是被一個「凶」退回，第二次呼叫多花 596 秒。而這件事程式
    做得完 —— `CLAUDE.md`：能算的不要留給要求，能換的不要留給重寫。

    換的是 `SIMPLIFIED_FIELDS`，跟 `simplified()` 讀的是同一份名單，不然
    「換過的」和「被擋的」會慢慢分岔成兩套說法。

    逐字換，理由寫在 `facts.in_traditional()` 的 docstring 裡（整句丟
    opencc 會把「限制造成」弄成「限製造成」）。

    **這不是萬靈的**：簡繁一對多的字沒有上下文就只能挑一個，挑錯了換出來
    仍然是繁體字，門看不出來（后→後 對「皇后」是錯的，干→幹 對「干擾」
    是錯的）。所以門留著，而且改過哪些字要寫進文案檔 —— 靜靜換掉跟靜靜
    回報零是同一種失敗。
    """
    from core import facts as facts_module         # 反向 import，放在函式裡
    changed = []
    for field in own_text_fields(line):
        before = str(line.get(field) or "")
        if not before:
            continue
        after = facts_module.in_traditional(before)
        if after != before:
            line[field] = after
            changed.append({"field": field,
                            "chars": "".join(sorted({was for was, now
                                                     in zip(before, after)
                                                     if was != now})),
                            "before": before, "after": after})
    return changed


# 中文字之間的半形標點。**兩邊都要是中文字**才換 —— 只看標點本身的話，
# 「AMC,Netflix」和「1,200」會一起被換成全形，那是壞掉不是修好。
_HALFWIDTH = re.compile(r"(?<=[\u4e00-\u9fff])\s*([,;:!?])\s*(?=[\u4e00-\u9fff])")
# 句尾的那一個。左邊是中文、右邊什麼都沒有 —— 上面那條要求兩邊都是中文，
# 所以「真的是併購害的嗎?」的問號漏掉了。分成兩條而不是把右邊放寬，
# 因為放寬之後 `他說:OK` 的冒號會被換掉。
_HALFWIDTH_END = re.compile(r"(?<=[\u4e00-\u9fff])\s*([,;:!?])\s*$")
_FULLWIDTH = {",": "，", ";": "；", ":": "：", "!": "！", "?": "？"}


def to_fullwidth(line: dict[str, Any]) -> list[dict[str, Any]]:
    """中文之間的半形標點換成全形，改的地方回報出來（就地改 `line`）。

    2026-09-13：模型偶爾整份切換成「書面正式」的寫法，連標點一起換成半形
    （`派拉蒙砸一千一百億,吃下華納兄弟`）。23 句全部這樣，兩次跑到（D20、
    D21），而兩次都是在語氣被指定成比較正式的東西的時候。

    **半形逗號在中文字之間會擠在一起**，字幕上一眼看得出來 —— 但它不會讓
    任何一道門亮，也不會讓壓片失敗。又一個「只在有人看的時候才存在」的錯。

    跟 `to_traditional()` 同一個位置、同一個形狀：能換的不要留給重寫，
    換過什麼寫進文案檔（`punctuated`），不要靜靜改掉。

    只換**中文字之間**的：`AMC,Netflix` 那種是英文的分隔，換了反而錯；
    `1,200` 的千分位同理。所以左右都要是中日韓統一表意文字才動。
    """
    changed = []
    for field in own_text_fields(line):
        before = str(line.get(field) or "")
        if not before:
            continue
        swap = lambda m: _FULLWIDTH[m.group(1)]      # noqa: E731
        after = _HALFWIDTH_END.sub(swap, _HALFWIDTH.sub(swap, before))
        if after != before:
            line[field] = after
            changed.append({"field": field, "before": before, "after": after})
    return changed


_PERCENT = re.compile(r"^([0-9]+(?:\.[0-9]+)?)\s*[%％]$")
_FRACTION = re.compile(r"^([0-9]+)\s*/\s*([0-9]+)$")
_PLAIN = re.compile(r"^[0-9]+(?:\.[0-9]+)?$")


def _as_number(value: Any) -> float | int | None:
    """一格「本來就該是數字」的東西，換得掉就換，換不掉回 None。

    **只換沒有歧義的三種**：`19`、`19%`、`1/3`。帶字的（「超過 1/3」「約兩成」）
    一律不碰 —— 那些字有意思，把它們丟掉換成一個數，畫出來的卡片會少講一件
    模型想講的事，而且沒有人會發現。門留著擋那一種。
    """
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return value
    text = str(value or "").strip().replace(",", "").replace("，", "")
    if not text:
        return None
    if _PLAIN.fullmatch(text):
        return float(text) if "." in text else int(text)
    got = _PERCENT.fullmatch(text)
    if got:
        return float(got.group(1)) if "." in got.group(1) else int(got.group(1))
    got = _FRACTION.fullmatch(text)
    if got and float(got.group(2)):
        return round(int(got.group(1)) / int(got.group(2)) * 100, 1)
    return None


def to_numbers(line: dict[str, Any]) -> list[dict[str, Any]]:
    """把卡片上該是數字的欄位換成數字，改的地方回報出來（就地改 `line`）。

    跟 `to_traditional()` 同一個理由：`card_wrong` 擋得住 `"19%"`，但擋下來
    的代價是整份文案重寫。2026-09-08 好萊塢那一輪，29 句寫得好好的，五格
    長條圖長度寫成 `"1/3"`／`"19%"` 就整份退回 —— 而那五格程式換得掉。

    ## 為什麼不損失東西

    `cards._bars()` 的長度是 `value / biggest` 算出來的，**絕對數字不重要，
    只有比例重要**；而長條旁邊印的字是 `row[3]`，沒填才拿數字去頂。所以
    `"19%"` 的正確歸宿是兩格：`19` 進長度，`"19%"` 這串字進 `row[3]` 當標籤。
    畫出來跟模型想要的一模一樣，沒有一個字消失。

    只在 `row[3]` 是空的時候填 —— 模型自己寫了標籤就照他的。
    """
    spec = line.get("card")
    if not isinstance(spec, dict):
        return []
    kind = str(spec.get("kind") or "word")
    changed = []

    for field in (one for one, shape in (CARD_NEEDS.get(kind) or {}).items()
                  if shape == "number"):
        was = spec.get(field)
        now = _as_number(was)
        if now is not None and now != was:
            spec[field] = now
            changed.append({"field": field, "before": was, "after": now})

    if kind == "bars":
        rows = spec.get("rows")
        for at, row in enumerate(rows or []):
            if not isinstance(row, list) or len(row) < 2:
                continue
            was = row[1]
            now = _as_number(was)
            if now is None or now == was:
                continue
            row[1] = now
            while len(row) < 4:
                row.append("")
            if not str(row[3] or "").strip():
                row[3] = str(was).strip()
            changed.append({"field": f"rows[{at}]", "before": was,
                            "after": now, "label": row[3]})
    return changed


def simplified(script: dict[str, Any]) -> list[dict[str, Any]]:
    """Lines written in simplified characters.

    A gate rather than a line in the prompt, and it earned that the hard way:
    the first Qwen draft came back entirely in simplified, including the roles
    -- 疑点, 悬念 -- and `shapeless` caught it only by accident, because those
    happened not to be words the format knew. Any format that had listed them
    would have let a whole simplified script through.

    The prompt never asked for traditional. Nine gates and six thousand words
    of instruction, and the one thing every single caption depends on was in
    neither. So it is checked here, where forgetting to write it down cannot
    matter, and `{language.name}` fills the prompt from the same field.
    """
    wrong = []
    for index, line in enumerate(script.get("lines") or []):
        for field in own_text_fields(line):
            found = sorted({char for char in str(line.get(field) or "")
                            if _is_simplified(char)})
            if found:
                wrong.append({"line": index, "field": field,
                              "say": line.get("say", ""),
                              "chars": "".join(found),
                              "why": f"簡體字：{''.join(found)}"})
    return wrong


def tone_of_line(line: dict[str, Any]) -> str:
    """Which palette this shot is drawn in.

    One expression, because there were two. `samey` counted tone runs as
    `card.tone or line.tone`; the renderer read only `card.tone`. A script
    written cool → light → warm passed the gate as three sections and came out
    of the encoder as one flat blue, and nothing could have reported it: both
    halves were behaving exactly as written.

    A card may still name its own tone -- the ending sometimes wants to sit
    apart from the section it is in -- but the line is the default and the
    line is what the checks count.
    """
    card = line.get("card") or {}
    return str(card.get("tone") or line.get("tone") or "cool")


def samey(script: dict[str, Any]) -> list[dict[str, Any]]:
    """Runs of identical-looking shots.

    Found by laying the finished film out as one sheet, which is the only way
    it can be found: every one of those cards is fine on its own, and four of
    them in a row are a slideshow. The first ending ran six `word` cards
    together -- same size, same position, same ground -- and the eye has
    nothing to follow from one to the next.

    A run of borrowed shots is not counted. Photographs and clips differ from
    each other by being photographs of different things; two cards of the same
    kind differ only in their words.

    ## 色調那一半拿掉了（2026-09-07）

    這道門本來還管第二件事：同一個色調最多連續 12 句。而它**擋掉了 12 份
    別的模型寫的文案，12 份全部只因為這一條** —— 每一份的每一句都是 `cool`，
    於是「連續 17 句同色調」。

    拿掉的理由：一支片可以整片一個調子，那是風格不是缺陷。強迫換色調是為了
    變化而變化，不是在守什麼會壞掉的東西 —— 而這個檔案裡其他每一道門都指向
    一個具體的、看得見的損害（沒燒 credit、字被切掉、一片投影片、簡體字）。

    「連續三張同種類的卡」那一半留著：那個有損害 —— 一樣的大小、一樣的位置、
    一樣的底色，眼睛從一張到下一張沒有東西可以跟。色調不一樣，色調是整片的
    氣氛，而氣氛一致是正常的。
    """
    most = rules_module.of(script, "cards.same_kind_run", 3)
    lines = script.get("lines") or []
    faults, run = [], []

    def close(group: list[tuple[int, str]], limit: int, what: str) -> None:
        if len(group) > limit:
            faults.append({
                "line": group[0][0], "why": f"連續 {len(group)} 句都是"
                                            f"{what}「{group[0][1]}」，最多 {limit}",
                "lines": [index for index, _ in group]})

    for index, line in enumerate(lines, start=1):
        card = line.get("card") or {}
        kind = str(card.get("kind") or "") if not is_real(line.get("show")) else ""
        if kind and run and run[-1][1] == kind:
            run.append((index, kind))
        else:
            close(run, most, "卡片")
            run = [(index, kind)] if kind else []
    close(run, most, "卡片")
    return faults


def blocking(key: str, script: dict[str, Any] | None = None) -> bool:
    """這一道門現在擋不擋。

    `assets/rules.json` 的 `gates` 那一節，一道一個開關，寫 `false` 就只算
    不擋。片型可以自己蓋掉（`rules.of()` 先看片型）。沒寫的照 `GATES`／`SUMS`
    表上那一欄的預設。

    ## 「不擋」不等於「不算」

    關掉的門照樣被 `measure()` 算、照樣顯示在 `/gates` 和文案頁上 —— 少的只有
    「擋下來」這個動作。這是刻意的：**一個算不出來的數字才是真的消失**，
    而一個算得出來、看得見、但不阻止任何事的數字，至少還能被人看到。

    ## 為什麼需要這個開關

    2026-09-10：要看模型「原本想寫什麼」的時候，門會把它退回重寫，而重寫
    一次是十幾分鐘、一塊多美金。關掉之後看到的是第一版的樣子 —— 那才是
    prompt 的成績單，被門修正過的不是。

    **這是開發用的**。門全部關掉壓出來的片子，簡體字、畫不出來的卡片、
    指不到的檔案都會一路走到成品。
    """
    known = dict((key, blocks) for key, _c, _k, blocks, _w in GATES)
    known.update((key, blocks) for key, _c, _k, blocks, _w in SUMS)
    fallback = known.get(key, True)
    if script is None:
        return bool(rules_module.at(f"gates.{key}", fallback))
    return bool(rules_module.of(script, f"gates.{key}", fallback))


def cardrun(script: dict[str, Any]) -> list[dict[str, Any]]:
    """一連好幾句都是卡片，中間沒有任何東西在動。

    **要的不是少寫幾張卡，是讓那幾張卡的底動起來。** 把其中一句整個換成
    情境影片，那句話要說的東西就沒有畫面配了 —— 話少了一句，問題只解決一半。
    所以這道門要的是：連續 {cards.card_run} 句以上都是卡片的時候，那幾句
    **每一句**的 `card` 都要有 `bg_stock`（一支情境影片當底），字照樣在，
    底不再是靜止的色塊。

    ## 底不是模型挑的了（2026-09-20）

    這道門本來要求模型在**每一句**的卡片上填 `bg_stock`。而它做不到：清單上
    一支情境影片只有一行「分組　搜尋詞　秒數」，看不到畫面。結果是聖保羅的
    正義宮墊在「英國空管執行長道歉」底下，而且同一段三句寫了三支不同的
    —— 三支各閃四秒，而情境影片本來就不是這件事的畫面。

    現在那一段共用一支、接著播，由定案那一步挑（`assign_grounds()` →
    `broll.ask_ground()`，真的把畫格打開來看）。`visual.md` 那條要求拿掉了。

    所以這道門現在問的是**定案有沒有挑到**（`bg_run`），不是模型有沒有填。
    它會叫的情況只剩一種：情境影片池裡沒有一支夠長。

    （壓片支援是 2026-09-10 之後補的：`cards._stock_ground()` 讓卡片畫在
    透明上，底由 ffmpeg 疊。那一段舊的說明說「還沒支援、不要拿去壓片」，
    已經不成立。）

    ## 它補的是哪一段

    `samey` 和 `cardbound` 中間漏掉的那一段。前者管「同一種形狀」連幾張，
    所以 word → number → ring → word 四句連著它沒話說；後者管卡片佔全片
    幾秒，管不到誰跟誰相鄰。而觀眾感覺到的是相鄰：四張字卡接在一起，字級、
    位置、底色都一樣，眼睛沒有東西可以跟。

    ## 為什麼是情境影片，不是照片

    這一段是「講道理」的句子，三種補法只有一種划算：

        配照片    照片算進實拍，`still_enough` 的分母跟著大，
                  它要的「會動」秒數也跟著漲 —— 自找麻煩
        配卡片    就是現在這個結果
        配情境影片 三道門的數字都不動，而且情境影片本來就不准配事實句，
                  講道理的句子正好是它唯一合法的去處

    而那也是這道門存在的理由：71 份文案裡 87% 一支情境影片都沒用到，不是
    模型不聽話，是**沒有任何一個數字因為用了它而變好**。`visual.md` 寫著
    「講道理可以用卡片，也可以用情境影片」——那是 B 類的規則（規範動作），
    這個專案違反過的規則全部是 B 類。所以它變成一道門。
    """
    most = int(rules_module.of(script, "cards.card_run", 3) or 0)
    if most <= 0:
        return []
    lines = script.get("lines") or []
    faults, run = [], []

    def close(group: list[tuple[int, dict[str, Any]]]) -> None:
        if len(group) < most:
            return
        bare = [index for index, line in group
                if not str((line.get("card") or {}).get("bg_run")
                           or (line.get("card") or {}).get("bg_stock") or "")]
        if not bare:
            return
        faults.append({
            "line": group[0][0],
            "why": f"第 {group[0][0]}–{group[-1][0]} 句連續 {len(group)} 句"
                   f"都是卡片，而這一段沒有共用的底 —— 定案那一步"
                   f"（`assign_grounds()`）沒挑到，可能是情境影片池裡"
                   f"沒有一支夠長（那一段要幾秒見文案）",
            "lines": bare})

    # 「哪幾句連在一起」問 `card_runs()`，不自己再數一遍 —— 壓片那邊也要問
    # 同一件事（那一段共用哪一支底），兩份會分岔。
    for got in card_runs(lines):
        close([(at, lines[at - 1]) for at in got])
    return faults


def card_runs(lines: list[dict[str, Any]]) -> list[list[int]]:
    """連續都是卡片的那幾段，每段是那幾句的位置（從 1 起算）。

    **`cardrun()` 和壓片共用這一支。** 一個問「這一段每一句的底都填了嗎」、
    一個問「這一段要共用哪一支底、每一句從第幾秒開始」—— 同一個「哪幾句
    連在一起」算兩遍，就是等它們哪天分岔（而分岔的那天是「門說過了，成片
    長得不一樣」）。
    """
    out: list[list[int]] = []
    run: list[int] = []
    for index, line in enumerate(lines, start=1):
        if is_outro(line):
            # **結尾卡永遠自己一格。** 它不是「又一張卡」—— 它重講一次整支
            # 片、放頻道標記，是唯一一格觀眾會停下來看的。把它併進前面那一
            # 段共用底，等於讓它跟第 10、11、12 句用同一支影片的尾巴，而那
            # 支影片是「跟主題無關、只負責讓畫面在動」的東西。
            if run:
                out.append(run)
            run = []
            continue
        if not is_real(line.get("show")) and not is_stock(line):
            run.append(index)
        else:
            if run:
                out.append(run)
            run = []
    if run:
        out.append(run)
    return out


def _stock_pictures(topic_name: str) -> set[str]:
    """這個題目收的照片裡，哪幾張是圖庫的（`kind == "stock"`）。讀不到題目就空的。"""
    if not topic_name:
        return set()
    from core import topic as topic_module
    try:
        pile = topic_module.peek(topic_module.name_of(topic_name))
    except (ValueError, FileNotFoundError):
        return set()
    return {str(one.get("file") or "") for one in (pile.get("sources") or {}).get("images") or []
            if one.get("kind") == "stock" and one.get("file")}


def _stock_ground_card(line: dict[str, Any], stock_files: set[str]) -> bool:
    """這張卡的底圖是不是圖庫（換掉也沒有丟掉真正的畫面）。

    底圖池（`assets/backgrounds/`）全是圖庫；題目收的照片照它的 `kind`；沒有底圖也算 ——
    反正沒有真正的畫面。其他（新聞照、畫格、維基……）都不是。"""
    picture = str((line.get("card") or {}).get("bg") or "")
    return (not picture or picture.startswith("assets/backgrounds/")
            or picture in stock_files)


def shared_ground(measured: dict[str, Any], ask: bool = False,
                  topic_name: str = "", say=None) -> dict[int, tuple[str, float]]:
    """連續卡片那幾段，每一句該用哪一支底、從那支影片的第幾秒開始。

    回 `{句號: (底的編號, 從第幾秒)}`。只有連續 `cards.card_run` 句以上的
    那幾段才進來 —— 單獨一張卡沒有「接著播」這回事。

    ## 為什麼是一支，不是一句一支

    情境影片**不是這件事的畫面**（`build.py` 不燒它的出處，理由是燒了觀眾
    會以為那是現場）。所以它能做的事只有一件：讓畫面不要停住。而一支
    十一秒的影片連續播，比三支各閃四秒更像「畫面在動」—— 閃一下的那種
    觀眾只會看到三次切換，看不到任何一支在做什麼。

    2026-09-20 的成品就是三支各閃：齒輪、時鐘、柱廊，而第一支跟那一句
    （「官方每次的說法」）沒有任何關係。**模型挑的時候看不到畫面，也沒有
    任何一句話要求它挑對** —— `visual.md` 的情境影片那一節只講格式。

    ## 挑哪一支

    那一段裡**已經有人寫了的**優先（模型寫的 `bg_stock`，它至少讀過那一行
    搜尋詞）。都沒寫才由程式挑，而程式挑的判準見 `broll.calm_for()`。
    """
    most = int(rules_module.at("cards.card_run", 3) or 0)
    lines = measured.get("lines") or []
    if most <= 0 or not lines:
        return {}
    from core import broll as broll_module
    out: dict[int, tuple[str, float]] = {}
    stock_files = _stock_pictures(topic_name)
    for run in card_runs(lines):
        if len(run) < most:
            continue
        # **那一段只要有一張卡的底是真的照片，就不換。**（使用者 2026-10-13）
        #
        # 共用一支情境影片，是為了不讓幾支無關的圖庫影片輪流閃；它換掉的應該只有
        # 「本來就是圖庫」的底。T42 第 2–4 句：第 3 張的底是 AP 的投票所新聞照，
        # 被一支抱胸老先生的圖庫影片蓋掉，成片一張真的照片都沒出現。
        if not all(_stock_ground_card(lines[at - 1], stock_files) for at in run):
            continue
        want = sum(float(lines[at - 1].get("seconds") or 0) for at in run)
        # **已經定案過的優先。** 存在卡片上的 `bg_run` 是上一次挑的結果
        # （多半是模型看過畫格挑的），只要它還在、還夠長就照用 —— 每次
        # 定案重挑一次，等於每次存檔都可能換一支底，而那在畫面上看不出來。
        kept_run = next((str((lines[at - 1].get("card") or {}).get("bg_run") or "")
                         for at in run
                         if (lines[at - 1].get("card") or {}).get("bg_run")), "")
        if kept_run and broll_module.seconds_of(kept_run) >= want:
            clock = 0.0
            for at in run:
                out[at] = (kept_run, clock)
                clock += float(lines[at - 1].get("seconds") or 0)
            continue
        # （這裡本來有第二層：讀模型寫在 `bg_stock` 的那一支。`visual.md`
        # 從 2026-09-19 起明講「`bg_stock` 不用你填」，所以那一層永遠是空的
        # —— 一條不會被走到的路留著只會誤導讀程式的人。2026-09-25 拿掉。）
        pick = ""
        # **真的問一次。** `calm_for()` 看不到畫面，只能靠分組和長度猜 ——
        # 2026-09-20 量過那個差距：那一段要 11.44 秒，能用又夠長的有 65 支、
        # 橫跨七組，而它只從「抽象節奏」那 6 支裡挑。
        #
        # 問失敗（沒金鑰、讀不懂、挑了清單外的）就退回猜的那一支 ——
        # 問不到不該讓這一段變成素色底。
        if not pick and ask and topic_name:
            from core import topic as topic_module
            said = []
            for at in run:
                one = lines[at - 1]
                card = one.get("card") or {}
                bits = [str(card.get("title") or "")]
                for key in ("branches", "was", "now", "items"):
                    if card.get(key):
                        bits.append(str(card[key]))
                # `feel` 一起送：這一句要讓觀眾有什麼反應。**沒有它，挑底的模型
                # 只知道「這一段在講什麼事」，不知道「這一段要什麼感覺」** ——
                # 它推不出「這裡要一群人一臉茫然」（`docs/BIG.md` 二十六）。
                feel = str(one.get("feel") or "").strip()
                said.append(f"第 {at} 句　台詞「{one.get('say', '')}」"
                            f"　卡片：{'／'.join(b for b in bits if b)}"
                            + (f"　要的反應「{feel}」" if feel else ""))
            try:
                answer = broll_module.ask_ground(
                    topic_module.name_of(topic_name), said, want, say)
                pick = str(answer.get("pick") or "")
                # **問不到要出聲。** 這裡本來是 `except: pick = ""`，而那讓
                # 一次真的失敗（cwd 換了、resume 不到 session）安靜地退回
                # 程式猜的那一支 —— 七次呼叫全部失敗，跑得完、有結果，而
                # 「問模型挑底」這件事從來沒成功過。
                #
                # 退回猜的是對的（挑底失敗不該讓那一段變成素色底），
                # 退回而不說不對。
                if say and not pick:
                    say(1, 1, f"⚠ 第 {run[0]}–{run[-1]} 句問不到底"
                              f"（{answer.get('why', '')}）—— 改用程式挑的")
                elif pick and say:
                    say(1, 1, f"第 {run[0]}–{run[-1]} 句的底：{pick}"
                              f"　{answer.get('why', '')}")
            except Exception as error:                            # noqa: BLE001
                pick = ""
                if say:
                    say(1, 1, f"⚠ 第 {run[0]}–{run[-1]} 句挑底出錯"
                              f"（{type(error).__name__}：{str(error)[:60]}）"
                              f"—— 改用程式挑的")
        if not pick:
            pick = broll_module.calm_for(measured.get("topic") or "", want)
        if not pick:
            # 都挑不到就維持原樣：模型寫了什麼就是什麼，沒寫就素色底。
            # **不硬湊** —— 湊出來的就是「齒輪配官方的說法」那個症狀。
            continue
        clock = 0.0
        for at in run:
            out[at] = (pick, clock)
            clock += float(lines[at - 1].get("seconds") or 0)
    return out


def cardbound(measured: dict[str, Any]) -> list[dict[str, Any]]:
    """Whether the film leans on cards for more than its share of the time.

    The ceiling on borrowed footage has been gated since the beginning, for a
    reason that is about somebody else's rights. Nothing ever watched the
    floor, and the floor is the one the viewer feels: a run of cards is a
    slide deck with a voice over it, and it passes every other gate in this
    file because nothing about it is broken.

    `samey` is not this gate. It catches three of the same *kind* in a row and
    deliberately ignores runs of borrowed shots -- so a film can alternate
    word, number, ring, word, number, ring for ninety seconds and `samey` has
    no complaint to make. This one counts seconds, not neighbours.

    The floor is reachable in every case, because the same photograph may be
    shown on more than one line -- no rule in this file forbids it. Failing it
    means nobody went and looked at what was collected.
    """
    clock = measured.get("seconds") or 0
    least = measured.get("borrowed_least") or 0
    if not clock or not least:
        return []
    share = measured.get("borrowed_share") or 0
    if share >= round(least * 100):
        return []
    return [{"line": 0,
             "why": f"實拍只佔 {share}%，至少要 {round(least * 100)}% —— "
                    f"卡片佔了 {100 - share}%，那是有聲音的簡報",
             "lines": [index for index, line in
                       enumerate(measured.get("lines") or [], start=1)
                       if not is_real(line.get("show"))]}]


def key_term(script: dict[str, Any]) -> str:
    """這支片的核心詞：封面主標上 `*…*` 包起來的那幾個字。

    不另開欄位 —— 那個標記已經存在、模型已經在填，而它的定義正好是「這支片
    最扎人的那個東西」。多開一個欄位就是第二份。沒有標記就回空字串，門不叫。
    """
    import re                                                  # noqa: PLC0415
    tagline = str(((script.get("cover") or {}).get("tagline")) or "")
    found = re.findall(r"\*([^*]+)\*", tagline)
    return max((one.strip() for one in found), key=len, default="")


def late_key(script: dict[str, Any]) -> list[dict[str, Any]]:
    """核心詞第一次被唸出來是第幾句，太晚就出聲。

    2026-09-25 T21-D10：封面「AI 以後改叫這個」、第 1 句「宣布要幫 AI 改名」、
    第 4 句列了三個落選的選項 —— 「超級智慧」第 7 句才出現。觀眾是為了那個
    名字點進來的，等了一半。`spine.md` 只管結尾（每個關鍵詞要鋪過），這一道
    管開頭。

    找的是**唸出來的**那一版（`read`，沒有才退回 `say`）—— 卡片上有字不算，
    觀眾在聽。封面是挑畫面那一步才寫的，所以這道門只能在那之後跑；沒有封面
    或沒有 `*…*` 就是沒東西可查，不叫。
    """
    key = key_term(script)
    if not key:
        return []
    most = int(rules_module.at("structure.key_by_line", 3) or 3)
    lines = script.get("lines") or []

    def bare(text: str) -> str:
        """比對之前，把詞裡面的標點和空白拿掉。

        **`A.I.` 和 `AI` 是同一個詞。** 2026-09-26 英文版：封面寫
        `*AI Force*`、第 1 句寫 `An A.I. Force.`，字面對不起來，這道門就報
        「整支片沒有唸出來過」—— 而觀眾第一句就聽到了。中文沒有這種寫法
        的分歧，所以一直沒遇到。
        （本來已經有一個 `replace(" ", "")` 在處理空白，那是同一件事只做了
        一半 —— 標點也要。）

        **`25年後` 和 `二十五年後` 也是同一個詞**（2026-10-01 T25）：封面寫阿拉伯
        數字、台詞寫中文數字。數字照 `misread` 那道門的做法先換成阿拉伯數字（`_digits()`）。
        """
        return re.sub(r"[^0-9A-Za-z一-鿿]", "", _digits(text)).lower()

    want = bare(key)
    for at, line in enumerate(lines, start=1):
        said = str(line.get("read") or line.get("say") or "")
        if key in said or (want and want in bare(said)):
            if at <= most:
                return []
            return [{"line": at, "say": str(line.get("say") or "")[:40],
                     "why": f"核心詞「{key}」第 {at} 句才唸出來（要在第 {most} 句之內）"}]
    return [{"line": 0, "say": "",
             "why": f"核心詞「{key}」整支片沒有唸出來過"}]


def unsigned(script: dict[str, Any]) -> list[dict[str, Any]]:
    """A film that stops instead of ending.

    The last frame is where attention is highest -- someone who has just
    followed an argument to its end is, for about half a second, looking
    straight at the thing that made them follow it. That half second is the
    only moment anybody subscribes, and it was being spent on another caption
    like all the others.

    So the last line is an `outro`: one sentence worth repeating to a friend,
    with the channel mark in the corner. Checked rather than remembered,
    because "don't forget the end card" is precisely the kind of rule that
    lives in a document and gets forgotten.
    """
    if not rules_module.at("ending.required", True):
        return []
    lines = script.get("lines") or []
    if not lines:
        return [{"why": "沒有句子"}]
    last = lines[-1]
    card = last.get("card") or {}
    if not is_outro(last):
        return [{"line": len(lines), "say": last.get("say", ""),
                 "why": "最後一句要是 outro：一句帶得走的話，右下角放頻道標記"}]
    if not str(card.get("title") or "").strip():
        return [{"line": len(lines), "say": last.get("say", ""),
                 "why": "outro 沒寫那句帶得走的話"}]
    least, most = rules_module.of(script, "ending.points", [3, 4])
    points = [one for one in (card.get("points") or []) if str(one).strip()]
    if not least <= len(points) <= most:
        return [{"line": len(lines), "say": last.get("say", ""),
                 "why": f"outro 的摘要有 {len(points)} 條，要 {least}–{most} 條"}]
    # 嘴巴念的要是畫面印的那句話的**結尾那一段**。這裡以前寫著「say 通常跟
    # title 不一樣」，結果是嘴巴講一件事、畫面印另一件事，兩者毫無關係 ——
    # 觀眾耳朵聽到的和眼睛看到的，理應是同一支片最後一刻的同一句話。
    #
    # 不要求完全相等：`title` 可以在前面多鋪一句只出現在畫面上、不用念出來
    # 的話（例如「帳單漲的不是電費／是他們插隊用的那條線」，只有後半句要
    # 念），但 `say` 有講的每一個字，都要逐字出現在 `title` 的結尾。
    # 標點、換行不算數，那是排版，不是內容。
    said = _bare_words(last.get("say", ""))
    if not said or not _same_ending(str(card.get("title") or ""),
                                    str(last.get("say") or "")):
        return [{"line": len(lines), "say": last.get("say", ""),
                 "why": "outro 的 say 要逐字出現在 title 的結尾（標點、換行不算）"}]
    return []


def _same_ending(title: str, say: str) -> bool:
    """結尾卡的字和台詞，是不是同一句話的結尾。標點、換行不算數。

    **兩個方向都算數，一個成立就好**（使用者 2026-09-24）：

    ```
    title 的結尾是 say    畫面在前面多鋪一句只印不唸的話
    say 的結尾是 title    畫面砍掉台詞開頭的講述語
    ```

    第二個方向本來不准，而它擋掉的是**模型做對的事**：川普那支的台詞是
    「他只補一句：這部隊像太空軍…」，模型把「他只補一句：」從畫面上拿掉 ——
    那六個字是講給耳朵聽的轉折語，印在結尾卡上多餘，而旁白唸它剛剛好。

    這裡本來還有一條「只准砍在標點上」的護欄，擋的是「畫面只剩兩個字」那種
    亂砍。**拿掉了**：那種事一次都沒發生過，而這個專案的規矩是「門擋的是
    每次都可能重犯的錯，不是拿長期成本買一個假想的問題」。要求寫在
    `visual.md` 裡（使用者 2026-09-24：「去改 prompt，不要在這邊猜 LLM 會亂搞」）。
    """
    # 不分大小寫：英文砍掉台詞開頭之後，第一個字要改成大寫（the → The）。
    bare_t, bare_s = _bare_words(title).casefold(), _bare_words(say).casefold()
    return bool(bare_t) and (bare_t.endswith(bare_s) or bare_s.endswith(bare_t))


def outro_lead(line: dict[str, Any]) -> str:
    """結尾卡畫面上多鋪的那一句（引子）：`title` 去掉結尾的 `say` 剩下的那一段。沒有就空字串。"""
    card = line.get("card") or {}
    title, said = str(card.get("title") or ""), _bare_words(line.get("say") or "")
    bare = _bare_words(title)
    if not said or not bare.endswith(said) or bare == said:
        return ""
    # 在原本的 title 裡找到台詞開始的位置（標點、換行不算），前面那一段就是引子
    count = len(bare) - len(said)
    kept = 0
    for index, ch in enumerate(title):
        if _bare_words(ch):
            if kept == count:
                return title[:index].strip()
            kept += 1
    return ""


def dangling_lead(line: dict[str, Any]) -> str:
    """結尾卡的引子是不是**講一半**：最後一個字是「的」「是」「把」這種後面一定還有話的字
    （`ending.lead_dangling`）。是的話回那個字，不是回空字串。

    2026-10-01 T24：「真正壓垮東京人的」接上抄過來的「下到最後，連萵苣都遭殃」，
    兩段接不成一句話 —— 而台詞是抄的、不能動，該改的只有引子。拉丁字的語言不查
    （英文的引子以前都是完整的句子，這張字表也只有中文）。"""
    lead = outro_lead(line)
    if not lead or re.search(r"[A-Za-z]{3}", lead):
        return ""
    tail = re.sub(r"[\s，。！？、：；,.!?:;—…「」]+$", "", lead)[-1:]
    words = set(str(one) for one in (rules_module.at("ending.lead_dangling", []) or []))
    return tail if tail in words and not re.search(r"[，。！？、：；,.!?:;—…]$", lead) else ""


def _bare_words(text: str) -> str:
    """一句話只留文字，方便比對是不是同一句 —— 標點、換行、空白都不算數。"""
    import re as re_module
    return re_module.sub(r"[\s，。！？、,.!?\n]", "", str(text or ""))


def out_of_order(given: list[str], roles: list[str] | None = None) -> str:
    """Where a sequence of 起承轉合 stops going forwards.

    Separate from `structure` because it answers a different question at a
    different moment: `structure` reports on a finished script, this one is
    asked before an edit is accepted. A story can be short of 承 while it is
    being written; it cannot have 合 in front of 轉 at any point, because that
    is not a shape anybody is working towards.
    """
    roles = roles or ROLES
    seen = [roles.index(role) for role in given if role in roles]
    for index in range(1, len(seen)):
        if seen[index] < seen[index - 1]:
            return f"「{roles[seen[index]]}」不能排在「{roles[seen[index - 1]]}」後面"
    return ""


def uncredited(script: dict[str, Any],
               sources: dict[str, dict[str, Any]] | None = None,
               footage: dict[str, dict[str, Any]] | None = None
               ) -> list[dict[str, Any]]:
    """Borrowed shots with nobody's name on them.

    This one had already been written down twice -- COLLECTING.md says the
    credit has to reach the screen, the prompt says it -- and the first cut of
    the film went out with none of its three quotations credited. `clip_cut`
    refuses to *crop* without a credit, and nothing was cropped, so the guard
    never fired; the join from a file to the broadcaster who shot it existed
    only in the web handler, so the builder passed an empty string and ffmpeg
    dutifully drew nothing. The channel logos survived, which is why it was not
    obvious.

    Taking someone's pictures and putting our own words on them without saying
    whose they are is misappropriation whatever the intent, so this is a gate
    and not a warning.
    """
    sources, footage = sources or {}, footage or {}
    topic = script.get("topic", "")
    lack = []
    for index, line in enumerate(script.get("lines") or [], start=1):
        # 卡片背景圖跟這句話本身借了誰的畫面是兩件事，各查各的。背景圖的
        # 出處在 `writer.fasten_card_bg()` 就摺進 `note` 了——這裡只確認
        # 那次摺真的發生過，不是漏了、或者後來被卡片編輯器手動蓋掉。
        card = line.get("card")
        bg = card.get("bg") if isinstance(card, dict) else None
        if bg:
            held = sources.get(str(bg)) or {}
            credit = str(held.get("credit") or "")
            # 要出現的是哪一段，問 `credit_mark()` —— 寫進卡片的那一支
            # （`writer._note_credit()`）寫的是完整的出處，而完整的出處裡
            # 一定含這一段。以前這裡拿 `outlet` 去比，CC BY-SA 的圖永遠
            # 不過：它的 outlet 是「維基百科」，而授權要求的是作者。
            want = credit_mark(held)
            if credit and want and want not in str(card.get("note") or ""):
                lack.append({"line": index, "say": line.get("say", ""),
                             "why": f"卡片背景（{held.get('outlet') or '這張圖'}）沒有出處"})
        if not needs_credit(line, sources):
            continue
        if not credit_line(line, sources, footage, topic, script):
            who = sources.get(line.get("pic") or "", {}).get("outlet")
            lack.append({"line": index, "say": line.get("say", ""),
                         "why": "這段影片查不到是哪一台的" if is_clip(line)
                                else f"{who or '這張圖'} 沒有出處"})
    return lack


def needs_credit(line: dict[str, Any],
                 sources: dict[str, dict[str, Any]] | None = None) -> bool:
    """Whether somebody's name has to appear while this shot is on screen.

    A stock photograph asks for nothing -- the Pexels licence is explicit about
    it, and burning 「畫面來源」 onto a lit substation at dusk would tell the
    viewer it is a picture of this story, which is worse than saying nothing.
    Everything else borrowed does: a lifted frame is the broadcaster's, and a
    Commons photograph carries the author and licence it was fetched under.

    報導照片（`press`）2026-09-15 加進來。它跟新聞畫格是同一種東西：從別人
    刊出的東西上拿下來的。出處寫的是**刊出它的那家媒體**，不是攝影師 ——
    我們不知道是誰拍的，而圖說裡的署名只有六成抓得到、抓到的還多半帶著雜訊
    （`docs/PRESS-CREDIT.md`）。掛一個錯的人名比掛一個籠統的來源更糟。
    """
    # **問資料，不問散文**（跟 `drawn()` 同一個理由）。本來第一行是
    # `is_real(line["show"])`，而 `show` 是寫稿的人寫的一句話：手寫的文案留空，
    # 空字串不算實拍 —— 2026-11-16 T47-D12 兩張華納劇照、四段 Foyege 原片一行出處都沒燒，
    # `uncredited` 門問的是同一支，所以報通過。
    if drawn(line) or is_stock(line):
        return False
    if is_clip(line):
        return True
    source = (sources or {}).get(line.get("pic") or "")
    if not source:
        return False                       # already reported as unpicked
    return source.get("kind") in ("real", "frame", "press")


def credit_mark(held: dict[str, Any] | None) -> str:
    """一張圖的出處裡，**非出現不可的那一段**。卡片上和門都問這一支。

    兩種素材的必要資訊不同：

    ```
    報導照片／新聞畫格   credit「畫面來源：AP News」   必須有的是媒體名
    維基／CC BY-SA      credit「某某人／CC BY-SA 4.0」 必須有的是作者和授權
    ```

    門本來一律拿 `outlet` 去比，於是 CC 的圖永遠過不了 —— 它的 outlet 是
    「維基百科」（我們在哪裡找到的），而授權要求的是作者，卡片上寫的也正是
    作者。**寫的人照授權寫，門照來源查，兩邊都「照自己寫的做」。**

    比整串也不行：英文版的卡片寫「Footage: AP News」，中文存的是
    「畫面來源：AP News」—— 前綴照語言換，比整串那一條永遠不會過。

    所以取的是「冒號後面、斜線前面」那一段：前綴拿掉、授權條款拿掉，
    剩下的就是那個人或那家的名字。
    """
    held = held or {}
    credit = str(held.get("credit") or "").strip()
    if not credit:
        return str(held.get("outlet") or "").strip()
    return credit.split("：")[-1].split("／")[0].strip()


def note_line(line: dict[str, Any],
              sources: dict[str, dict[str, Any]] | None = None,
              which: str = "") -> str:
    """字幕底下那一行說明：有 `gist` 就用它，沒有才退到照片的描述。

    **兩者是為不同的人寫的**，所以退回去的那一份要修剪過才能上畫面：

    ```
    gist   寫給觀眾     「查爾斯三世是英國國王」      中位 24 字
    shot   寫給挑圖的人  「PBS 左右分割：左為棚內男主播…」中位 68 字、最長 157
    ```

    照抄的話會發生兩件事：字級被壓到看不清（兩行放得下 26 個字），而且觀眾
    讀到的是「左右分割」「OTS 圖卡」這種講版面的話。這個專案犯過一次同一種錯
    —— 三句說明一字不差地抄了事實清單上寫給挑事實的人看的備註。

    所以只取**第一個子句**，而且超過兩行就不放：說不清楚就不要說。回空字串
    的意思是「這一句底下沒有說明」，那是誠實的，比放一行看不懂的好。

    真正的修法是看圖那一步多寫一句給觀眾看的，這裡是在那之前的權宜。
    """
    said = str(line.get("gist") or "").strip()
    if said:
        return said
    # **照片的描述只有中文一份**（看圖那一步用中文寫）。英德版退到它，等於在英文字幕底下燒中文 ——
    # 2026-10-09 T31 英文版第 3、4 頁會是「漢密爾頓在自家公司」。`which` 是這份文案的語言，不是中文
    # 就不退，沒有說明就不放。
    from core import language as language_module
    if which and which != language_module.HOME:
        return ""
    source = (sources or {}).get(str(line.get("pic") or "")) or {}
    # 看圖那一步寫的、**給觀眾看的那一行**。它已經照 `look.label_chars` 寫短，
    # 也已經被要求不要講版面，所以直接用，不用修剪。
    label = str(source.get("label") or "").strip()
    # **有這一格就用它，空的也是答案**：看圖那一步的約定是「缺席＝沒判過，空字串＝判過、說不清楚
    # 就不說」。本來寫 `if label`，空字串照樣退到 `shot` —— 2026-10-09 T31 第 9 頁模型判定「一支手機
    # 沒什麼好說」，畫面上還是燒著「現代智慧型手機與阿波羅時代舊電腦電路板並列對比」。
    if "label" in source:
        return label
    # 沒有 `label` 的（收集時還沒有這一欄）才退到 `shot`。它是寫給挑圖那一步
    # 的模型看的，所以要修剪；重看過圖之後這一段就用不到了。
    shot = str(source.get("shot") or "").strip()
    if not shot:
        return ""
    # 第一個會停的標點就切。冒號也算 —— 「PBS 左右分割：…」那種，冒號前面
    # 才是這張圖是什麼台的，後面全是版面。
    for at, ch in enumerate(shot):
        if ch in "，。、：；！？" and at >= 8:
            shot = shot[:at]
            break
    most = int(rules_module.at("caption.per_row", 13)) * 2
    return shot if len(shot) <= most else ""


def credit_line(line: dict[str, Any],
                sources: dict[str, dict[str, Any]] | None = None,
                footage: dict[str, dict[str, Any]] | None = None,
                topic: str = "",
                script: dict[str, Any] | None = None) -> str:
    """The words to burn onto this shot, or empty if it needs none.

    One function, because there were two and only one of them drew anything.
    `uncredited` asked whether the *pile* recorded a credit; `build` burned one
    only inside `clip_cut`. Both were behaving exactly as written, and the
    result was that every photograph -- news frames lifted from a broadcast,
    CC BY-SA photographs whose licence requires attribution -- reached the
    screen with nobody's name on it, on five finished films, with the gate
    reporting 通過 every time. Fourteen per cent of one of them.

    That is the same shape as the first time this happened: the join from a
    file to whoever shot it lived in one caller, so the other one passed an
    empty string and ffmpeg dutifully drew nothing. A gate that reads a
    different fact from the thing it is guarding is not guarding it.

    So the gate now asks this, and the builder draws this. There is one answer
    and both of them get it.

    `footage` (the topic's own videos, joined by file) is unused now -- a
    clip's outlet already sits on the passage row itself (`passages.from_facts()`
    puts it there), so there is nothing left to join. Kept as a parameter so callers
    do not all need editing the day something else needs it.
    """
    sources, footage = sources or {}, footage or {}
    if not needs_credit(line, sources):
        return ""
    # 前綴照這支片的語言。一支英文的片在畫面上寫「畫面來源：AP News」，
    # 對英文觀眾就是一行看不懂的雜訊 —— 而它的功用正是要被看懂。
    shot, pic = credit_words(script)
    if is_clip(line):
        row = clip_of(topic, line) or {}
        # 人剪的片段（`passages.pin()`）出處是人寫的中文名，英文片印出「Footage: Foyege 弗曳哥（B 站）」
        # （2026-11-17 莉莉英文版）。段落上可以多存 `outlets: {語言: 寫法}`，有這種語言的就用它。
        from core import language as language_module
        who = (row.get("outlets") or {}).get(language_module.of_script(script or {})) or row.get("outlet", "")
        return f"{shot}{who}" if who else ""
    source = sources.get(line.get("pic") or "") or {}
    if source.get("kind") == "frame":
        # 截下來的那一格還是那一台的 —— 凍住一張畫面不會讓它變成我們的。
        who = source.get("outlet", "")
        return f"{shot}{who}" if who else ""
    if source.get("kind") == "press":
        # 報導照片的 `credit` 存的就是完整那一句（`畫面來源：某家`），
        # 所以直接用 —— 加前綴會變成「圖片：畫面來源：PBS NewsHour」。
        # 收集的時候存的是中文那一句，換語言的時候把前綴換掉。
        stored = str(source.get("credit") or "")
        if not stored:
            return ""
        said = shot + stored.split("：", 1)[-1] if "：" in stored else stored
        # 看圖時判成示意圖（AI 生成、電腦繪圖、復原圖）的，出處後面標出來 —— 觀眾才不會當成實物
        if source.get("form") == "示意圖":
            from core import language as language_module
            said += str(language_module.at(language_module.of_script(script or {}),
                                           "credit.illustration"))
        return said
    # Commons：作者和授權都要，那是 CC BY 的條件，不是禮貌。
    # 查不到作者的，收集時存的是來源名「維基百科」（`topup._shot()`）—— 那是中文字，照語言換
    # （2026-10-09 英文片印著「Image: 維基百科」）。
    said = str(source.get("credit") or "")
    if said == rules_module.at("credit.wikipedia"):
        from core import language as language_module
        said = str(language_module.at(language_module.of_script(script or {}), "credit.wikipedia"))
    return f"{pic}{said}" if said else ""


def credit_words(script: dict[str, Any] | None) -> tuple[str, str]:
    """這支片的出處前綴：(借來的畫面, 圖片)。

    中文那兩句是預設；別的語言在 `assets/languages/<那一種>.json` 的
    `credit` 裡蓋掉。**`script` 可以是 None** —— 舊的呼叫點沒有那個參數，
    那時候就是預設。
    """
    from core import language as language_module
    which = language_module.of_script(script or {})
    return (str(language_module.at(which, "credit.footage", "畫面來源：")),
            str(language_module.at(which, "credit.picture", "圖片：")))


ROLES = rules_module.at("structure.roles", ["起", "承", "轉", "合"])


def roles_of(script: dict[str, Any]) -> list[str]:
    """The role vocabulary this script is written in.

    An argument runs 起承轉合; a story runs 場景／事件／疑點／懸念. Both are
    checkable in exactly the same way -- all present, in order, each with
    enough lines -- and neither can be checked against the other's words.
    """
    return rules_module.of(script, "structure.roles", ROLES)


def structure(script: dict[str, Any],
              measured: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    """Whether the thing has a shape.

    "It should have a beginning, a development, a turn and a landing" cannot be
    checked, and saying it in a prompt is how it goes unread. What can be
    checked is whether the writer *said* which line is which -- so every line
    declares a role, and this checks the declaration: all four present, in
    order, and the turn inside the first third.

    That does not make the turn good. It makes the unanswerable question small:
    from "is this script well structured" down to "is this one turn a real
    reversal or just the same thing said again", which is what the second pass
    is for.
    """
    measured = measured or measure(script)
    roles = roles_of(script)
    lines = measured["lines"]
    faults = []
    given = [line.get("role") for line in lines]
    if any(role not in roles for role in given):
        return [{"why": "每一句都要標 " + "／".join(roles),
                 "lines": [index + 1 for index, role in enumerate(given)
                           if role not in roles]}]

    # 每一種角色至少幾句。兩個來源取嚴的那個：
    #
    #   least_per_role   片型寫死的絕對句數（story 的 場景3／事件3／疑點4／懸念2）
    #   least_share      佔全片的比例（共用 0.08）
    #
    # 為什麼要比例：只有絕對下限的時候，「五種都有」的最省力解是四種各一句、
    # 其餘全丟給「解釋」。29 份 argue 量出來吸引 8%、打破 8%、解釋 56%，而
    # 「打破」最低只有 3% —— 32 句的片子，整支唯一的轉折只有一句四秒。
    # **下限擋得住「一句都沒有」，擋不住「只有一句」。**
    share = float(rules_module.of(script, "structure.least_share", 0) or 0)
    floor = -(-len(lines) * share // 1) if share else 0     # 無條件進位
    for role in roles:
        least = max(int((rules_module.of(script, "structure.least_per_role")
                         or {}).get(role, 0)), int(floor))
        if least <= 0:
            continue
        got = given.count(role)
        if got < least:
            faults.append({"why": f"「{role}」只有 {got} 句，至少要 {least} 句"
                                  f"（全片 {len(lines)} 句的 {share:.0%}）"})

    # **有些角色也有上限。**
    #
    # 下限擋得住「一句都沒有」，擋不住「寫太多」—— 而收尾那一段寫太多有一個
    # 固定的長相：一句收場白接一句收場白，每一句都在收同一件事。2026-09-21
    # 盤點 13 份 argue，13 份的結尾都是連續三句「回報」（「一個事實，各自
    # 表述」「真正的難題，與論戰難分勝負」「柯南有好多個，但真相只有一個」），
    # 而三句兩兩的字面相似度只有 0.07 —— **沒有任何一道門看得到它**。
    #
    # 只有宣告了的角色有上限（片型或講法的 `most_per_role`），沒宣告就不管。
    most = rules_module.of(script, "structure.most_per_role") or {}
    for role, cap in most.items():
        got = given.count(role)
        if cap and got > int(cap):
            faults.append({"why": f"「{role}」寫了 {got} 句，最多 {cap} 句 ——"
                                  f"收尾寫太多會變成一句收場白接一句收場白，"
                                  f"每一句都在收同一件事"})

    order = [roles.index(role) for role in given]
    if order != sorted(order):
        back = next(i for i in range(1, len(order)) if order[i] < order[i - 1])
        faults.append({"why": f"順序亂了：第 {back + 1} 句的「{given[back]}」"
                              f"排在「{given[back - 1]}」後面"})

    clock = measured["seconds"] or 1
    # 哪一個角色是「轉」，**問宣告的那一格**，不要自己算 `roles[2]`。
    # 論證型的轉是第三個角色、說故事的是疑點 —— 那個巧合讓這裡寫死了位置，
    # 而 2026-09-21 argue 加了兩種四個角色的講法（代價／得利／對照／收梗），
    # `roles[2]` 變成「對照」，這道門就會去要求一個不存在的轉。
    # 宣告成空字串＝這一種沒有轉；`turn_before` 0 也是（story 本來就是）。
    which = rules_module.turn_of(script)
    turn = next((line for line in lines if line.get("role") == which), None)
    before = rules_module.of(script, "structure.turn_before", 0.34)
    if before and turn and turn["at"] > clock * before:
        faults.append({"why": f"「{which}」出現在 {turn['at']:.0f} 秒，"
                              f"超過前 {before * 100:.0f}%（{clock * before:.0f} 秒）"
                              f"，太晚了留不住人"})
    return faults


def rows_of(script: dict[str, Any], said: str,
            size: int | None = None) -> list[str]:
    """這一句的字幕折成幾行。**每一個要折字幕的地方都走這一支。**

    兩種寫法，因為兩種文字的邊界不一樣：

        預設（中文）  `wrap()` 照字數，一行 13 個方塊字。那一支還會挑
                     「每一行都收在標點上」的排法 —— 中文沒有空白，
                     標點是唯一看得見的邊界
        其他語言      `voiced.rows_for()` 照**實際畫出來的寬度**。英文一個
                     字母算一個字元，拿 13 去切會把 "connect Democratic
                     island" 拆成三行、每行兩三個字

    第二種不是新寫的：原聲片那一路早就踩過同一個坑，而它的修法就是量像素。
    這裡只是讓成片和門也走同一支。

    **所以英文沒有 `caption.per_row` 這個數字** —— 那一格的定義（一行幾個
    方塊字）在英文裡不成立，量寬度之後它就不需要了。`assets/languages/en.json`
    還留著一個 26，那是給「一句最多幾個字元」當參考用的，不是折行用的。
    """
    from core import language as language_module
    which = language_module.of_script(script)
    if which == language_module.HOME:
        return wrap(said)
    from core import build as build_module
    from core import voiced as voiced_module
    shape = build_module.shape_of({})
    return voiced_module.rows_for(said, build_module.W,
                                  int(size or shape["caption_size"]),
                                  build_module.FONT)




def stale(script: dict[str, Any]) -> list[dict[str, Any]]:
    """另一種語言那一份，是不是從一份後來被改過的文案長出來的。

    真正的判斷在 `core/twin.py` —— 那裡才知道兩版共用哪幾格。這裡只是讓它
    進 `GATES`，因為 `/gates` 那一頁和 `build()` 都是照那份清單跑的。
    """
    from core import twin as twin_module
    return twin_module.stale(script)

# 中文和阿拉伯數字都算。「一千三百」和「1300」是同一個數字，而模型兩種都寫。
FIGURE = re.compile(r"[0-9０-９]+|[一二三四五六七八九十百千萬億兩]{2,}")


def tiny(script: dict[str, Any]) -> list[dict[str, Any]]:
    """結尾卡的主體被縮到看不見。

    `fits()` 會把放不下的字一路縮小，**而它沒有下限** —— 寫多長都畫得出來，
    只是越來越小。2026-09-20 的英文版：最後一句 85 個字元，結尾卡要逐字含著
    它（`unsigned` 那道門），title 變成 117 字，規格字級 170 縮到 **24**，
    比底下那幾條摘要還小。整支片最後留在觀眾眼前的那一句，變成一行小字。

    中文那一支剛好 13 字、縮到 70，看起來沒事 —— 所以這個洞開了很久沒被
    發現。它只在句子長的語言上才炸，而英文版是後來才有的。

    **量畫出來的字級，不量字數。** 字數是原因，字級是症狀，而同樣的字數在
    不同語言、不同畫法下縮的程度不一樣（`_outro_lead` 的規格是 170，
    `_outro_card` 不是）。量症狀才不會漏。
    """
    lines = script.get("lines") or []
    if not lines:
        return []
    last = lines[-1]
    card = last.get("card")
    if not is_outro(last) or not isinstance(card, dict):
        return []
    title = str(card.get("title") or "")
    if not title:
        return []
    from core import cards as cards_module
    # **問畫它的那一支**，不要自己算一次。第一版自己算，而畫法後來改成會折行
    # —— 兩邊立刻給出不同的字級（門說 42、畫出來是 85），而畫面上看不出
    # 是哪一個在說謊。
    #
    # 「那一支」是 `card["drawn"]`，不是固定的 `_outro_lead`。2026-09-21：
    # D17 畫出來 36 級、D18 28 級（下限 56），而這道門一律拿 `_outro_lead`
    # 的規格去跑 `_outro` 的算法，量到 114／92，兩支都過。**五支畫法的
    # `title_size`、`title_rows`、能用的寬度都不一樣**，問錯一支等於沒問。
    way = str(card.get("drawn") or "_outro_lead")
    put = cards_module.slots_for(way, card)
    want = int(put.get("title_size") or 170)
    got, _ = cards_module.outro_title(card, way, room=cards_module.title_room(way))
    least = int(rules_module.at("ending.title_least_size", 56))
    if got >= least:
        return []
    return [{"line": len(lines), "say": last.get("say", ""),
             "why": f"結尾卡的主體 {len(title)} 字，規格字級 {want} 被縮到 "
                    f"{got} —— 低於 {least} 就比底下的摘要還小。"
                    f"結尾卡標題最多 "
                    f"{rules_module.lang_at('ending.title_chars', script.get('language'), 26)} 字"}]


def say_mark(say: str) -> str:
    """一句台詞的指紋。`read` 存著它寫作當下那一句的指紋（`read_of`）。

    只洗掉空白 —— 標點改了也算改了，因為 `read` 的停頓是照標點擺的。
    """
    import hashlib                                                # noqa: PLC0415
    return hashlib.sha1(re.sub(r"\s+", "", say).encode("utf-8")).hexdigest()[:10]


def resaid(script: dict[str, Any]) -> list[dict[str, Any]]:
    """台詞改過了，而口說稿還是照舊台詞寫的。

    ## 為什麼看不出來

    `read` 是 `say` 的改寫，寫完之後兩者之間沒有任何東西綁著。2026-09-24 的
    症狀：`redo(name, "mend")` 只改台詞、不重寫口說稿，於是

    ```
    文案頁上    新台詞
    成片字幕    舊台詞（字幕跟著 `read` 走）
    唸出來的    舊台詞
    ```

    **改了台詞、壓出來的片一個字都沒變，而每一道門都過。**

    ## 為什麼不逐字比

    量過 42 句：narrate 正當的改寫（「剪斷」→「切斷」、「太密了」→「頻率高得
    不尋常」）逐字命中率低到 0.68，而拿別句的 `read` 來配最高有 0.73 —— 兩群
    疊在一起，任何門檻都會誤擋真正在做事的改寫。

    所以改成記指紋：`_ask_narrate()` 寫 `read` 的時候蓋上那一刻 `say` 的指紋，
    對不上就是台詞後來改過。**一翻兩瞪眼，不用猜。**

    沒有 `read_of` 的不算（那是這道門之前寫的文案）—— 舊資料補不出指紋，
    而拿「沒有指紋」當成「有問題」會把每一份舊文案都擋下來。
    """
    out = []
    for index, line in enumerate(script.get("lines") or [], start=1):
        was = str(line.get("read_of") or "")
        if not line.get("read") or not was:
            continue
        if was != say_mark(str(line.get("say") or "")):
            out.append({"line": index, "what": "口說稿對不上台詞",
                        "why": f"第 {index} 句的台詞在寫完口說稿之後改過 —— "
                               f"唸出來和字幕都還是舊那一句。重跑 narrate"})
    return out


# 十以上的英文數字字（和序數）。一到十可以拼（字幕慣例），`hundreds of`／`thousands of` 這種概數不算。
_SPELLED_EN = re.compile(
    r"\b(eleven|twelve|thirteen|fourteen|fifteen|sixteen|seventeen|eighteen|nineteen|"
    r"twenty|thirty|forty|fifty|sixty|seventy|eighty|ninety|hundred|thousand|"
    r"eleventh|twelfth|thirteenth|fourteenth|fifteenth|sixteenth|seventeenth|eighteenth|nineteenth|"
    r"twentieth|thirtieth|fortieth|fiftieth|sixtieth|seventieth|eightieth|ninetieth|hundredth|thousandth)\b",
    re.IGNORECASE)


def spelled(script: dict[str, Any]) -> list[dict[str, Any]]:
    """英文的台詞、口說稿、說明裡，十以上的數字拼成了字。

    字幕跟著口說稿逐字出，所以 `nineteen ninety-four` 就是畫面上的一串字母（2026-10-09 T30 英文版），
    而英文字幕的慣例是寫數字；合成器看到 `1994` 自己會唸成 nineteen ninety-four。prompt 已經這樣要求
    （`lines-twin.md`、`narrate-twin.md`），這道門擋沒照做的。**只管英文**：德文的數字字跟一般詞黏在
    一起（`Jahrhundert` 是世紀），用字面比會誤擋，等有德文的例子再做。"""
    from core import language as language_module
    from core import narration as narration_module
    if language_module.of_script(script) != "en":
        return []
    out = []
    for index, line in enumerate(script.get("lines") or [], start=1):
        for field in ("say", "read", "gist"):
            text = narration_module.strip(str(line.get(field) or "")) if field == "read" else str(line.get(field) or "")
            hits = sorted({one.group(0) for one in _SPELLED_EN.finditer(text)})
            if hits:
                out.append({"line": index, "what": "數字拼成字",
                            "why": f"第 {index} 句的 {field} 有「{'、'.join(hits)}」—— 寫成阿拉伯數字"})
    return out


def misread(script: dict[str, Any]) -> list[dict[str, Any]]:
    """口說稿（`read`）合不合法。

    ## 為什麼需要這一道

    `writer._ask_narrate()` 在寫的當下就會驗一次，但那**只在寫文案的時候
    跑一次**。存檔之後手改一個 `⏸0.7`、或從別的地方複製一段 `read` 進來，
    沒有東西擋。

    ## 2026-09-23 之後這一步准改字了，所以擋的東西換了

    本來有一項「read 拿掉標記和標點要等於 say」。現在 `read` 的工作就是把
    十一個各自完整的標題改成一個人在講一件事，那一項擋的正是我們要的事，
    拿掉。接替它的兩項，都是「改字之後才會出現的錯」：

    ```
    開頭承上     「這還只是個別航班。光是第一天…」—— 前半句在講上一頁的事，
                 而畫面已經換到「一千三百班」。承上的話要放上一句的尾巴
    新的數字     「上百名乘客」—— 定稿和事實裡沒有這個數字。加主詞可以，
                 加事實不行；數字是最容易加出來、也最容易查的那一種
    ```

    第二項只擋數字，擋不住「它後來還是壞了」這種隱晦的新主張 —— 那只能靠
    prompt 和 `critic`。寧可漏抓不要誤報：誤報的門會被關掉。

    「停頓塞不下」那一項也拿掉了：頁的長度現在跟著音軌走（`core/flow.py`），
    沒有「塞不下」這回事。
    """
    from core import narration as narration_module
    from core import language as language_module
    which = language_module.of_script(script)
    out = []
    lines = script.get("lines") or []
    facts_text: str | None = None
    for index, line in enumerate(lines, start=1):
        said = str(line.get("say") or "")
        marked = str(line.get("read") or "")
        if not marked:
            continue
        for why in narration_module.faults(marked):
            out.append({"line": index, "what": "標記不合法",
                        "why": f"第 {index} 句：{why}"})
        spoken = narration_module.strip(marked).strip()
        if index > 1 and (head := _bridge_head(spoken, which)):
            out.append({"line": index, "what": "開頭承上",
                        "why": f"第 {index} 句的 `read` 以「{head}」開頭 —— "
                               f"承上的話要放在第 {index - 1} 句的尾巴，"
                               f"畫面在這一句開始時已經換了"})
        # 比對前把空白拿掉、全形轉半形：事實寫「2023 年」、口說稿寫「2023年」，
        # 是同一個數字 —— 第一版沒做這件事，第一次真跑就誤報。
        # **只比數，不比單位、不比寫法。** 口說稿「一萬四千個」對事實「一萬四千名」、
        # 「三千五百公尺」對事實「3,500 公尺」都是同一個數字，而第一版連單位
        # 一起當子字串比、中文數字也不換成阿拉伯數字 —— T2-D30 兩個「新的數字」
        # 全是誤報（2026-09-24）。兩邊都換成阿拉伯數字再比。
        near = _digits(said + str(line.get("gist") or ""))
        strange = [one for one in _amounts(spoken) if not _has_number(near, one)]
        if strange:
            if facts_text is None:
                facts_text = _digits(_facts_text(str(script.get("topic") or "")))
            strange = [one for one in strange if not _has_number(facts_text, one)]
        if strange:
            out.append({"line": index, "what": "新的數字",
                        "why": f"第 {index} 句的 `read` 出現「{'、'.join(strange[:3])}」"
                               f"，而定稿和事實裡都沒有 —— 加主詞可以，加事實不行"})
        if index == len(lines) and narration_module.strip(marked) != marked \
                and marked.rstrip().endswith(tuple("0123456789")):
            out.append({"line": index, "what": "整篇最後有停頓",
                        "why": "後面沒有東西了，停頓沒有意義"})
    return out


# `read` 不准用這些字開頭。它們都在回頭指上一句，而畫面在這一句開始的那一刻
# 已經換了 —— 承上的話該放在上一句的尾巴（`assets/prompts/narrate.md` 第三節）。
def bridge_heads(which: str | None = None) -> list[str]:
    """這種語言的口說稿，句子不該用哪些字開頭。

    **跟寫口說稿的 prompt 讀同一份**（`narration.no_lead`，每種語言各一份）。
    2026-09-28 之前這裡是寫死的一張表，中文多了「結果」而 prompt 沒寫（模型
    不知道的規矩，門卻會罰），德文一個字都沒有（德文版這一項永遠回 0）。
    表裡用「、」或「, 」隔開。
    """
    from core import language as language_module
    said = str(language_module.at(which, "narration.no_lead", "") or "")
    return [one.strip() for one in re.split(r"、|,\s*", said) if one.strip()]


def _bridge_head(spoken: str, which: str | None = None) -> str:
    """這一句是不是用承上的詞開頭。回那個詞，沒有就回空字串。

    拼音文字要整個字對上：`And` 不能抓到 `Andrew`、`So` 不能抓到 `Sonntag`。
    """
    for one in sorted(bridge_heads(which), key=len, reverse=True):
        if not spoken.startswith(one):
            continue
        after = spoken[len(one):len(one) + 1]
        if one[-1:].isascii() and one[-1:].isalpha() and after.isalpha():
            continue
        return one
    return ""


# 數量：數字加單位。只抓「數字＋單位」而不抓光的數字，因為「一起」「一樣」
# 「一下」裡的「一」不是數量 —— 抓光的數字會把每一句都報成新主張。
_AMOUNT = re.compile(
    r"([0-9][0-9,.]*|[零〇一二兩三四五六七八九十百千萬億兆]+)(?:多|餘|幾)?"
    r"(個小時|個月|個星期|班|人|小時|分鐘|毫秒|秒|天|年|次|萬|億|架|名|美元|歐元|英鎊|日圓|台幣|元|％|%|"
    r"公里|公尺|米|倍|個|件|國|家|場|季|月|週|日|歲|噸|條|台|座|艘)")


def _amounts(spoken: str) -> list[str]:
    """這一段裡的數量（連單位），照出現順序。英文只看阿拉伯數字。

    **單獨一個「一」不算數量。** 中文的「一＋量詞」大多是「某一個」的意思
    ——「另一班飛機」「一名乘客」說的是不定冠詞，不是它數過幾個。
    2026-09-23 這道門就是為「另一班飛機」誤報過一次，而誤報的門會被關掉。
    「一千三百班」「一百萬人」這種留著：數字不只一個字。
    """
    found = [one.group(0) for one in _AMOUNT.finditer(spoken)
             if one.group(1) != "一"]
    found += [one for one in re.findall(r"(?<![\w.])[0-9][0-9,.]*(?![\w])", spoken)
              if one not in "".join(found)]
    return found


def _squeeze(text: str) -> str:
    """拿掉空白、全形數字轉半形、「三個小時」寫回「三小時」。數字比對用的，
    兩邊都要過這一支 —— 口說稿把「三小時」講成「三個小時」是同一個數字，
    2026-09-23 這道門為它誤報過一次。"""
    import unicodedata                                            # noqa: PLC0415
    text = re.sub(r"\s+", "", unicodedata.normalize("NFKC", text))
    return re.sub(r"(?<=[零一二兩三四五六七八九十百千0-9])個(?=小時|月|星期)", "", text)


_CN_DIGIT = {"零": 0, "一": 1, "二": 2, "兩": 2, "三": 3, "四": 4, "五": 5,
             "六": 6, "七": 7, "八": 8, "九": 9}
_CN_UNIT = {"十": 10, "百": 100, "千": 1000, "萬": 10000, "億": 100000000, "兆": 10 ** 12}


def _cn_to_int(text: str) -> int:
    """「一萬四千」→ 14000、「三百五十」→ 350、「十二」→ 12、「二〇二三」→ 2023。"""
    if all(ch in _CN_DIGIT or ch == "〇" for ch in text):        # 逐字唸的：二〇二三
        return int("".join(str(_CN_DIGIT.get(ch, 0)) for ch in text))
    total, section, number = 0, 0, 0
    for ch in text:
        if ch in _CN_DIGIT:
            number = _CN_DIGIT[ch]
        elif ch in ("萬", "億", "兆"):
            total = (total + section + number) * _CN_UNIT[ch]
            section, number = 0, 0
        elif ch in _CN_UNIT:
            section += (number or 1) * _CN_UNIT[ch]
            number = 0
    return total + section + number


def _digits(text: str) -> str:
    """數字比對用的正規化：`_squeeze` 之後，中文數字換成阿拉伯數字、阿拉伯數字
    拿掉千分位逗號。兩邊都要過這一支。"""
    text = _squeeze(text)
    text = re.sub(r"(?<=[0-9]),(?=[0-9]{3})", "", text)
    return re.sub(r"[零〇一二兩三四五六七八九十百千萬億兆]{2,}|(?<![零〇一二兩三四五六七八九十百千萬億兆])[二兩三四五六七八九十百千萬億兆](?![零〇一二兩三四五六七八九十百千萬億兆])",
                  lambda m: str(_cn_to_int(m.group(0).replace("〇", "零"))), text)


# 量詞：「一萬四千個」「一萬四千名」「一萬四千人」是同一個數。比對前拿掉。
# 有意思的單位（公尺、美元、班、年…）留著 —— 「八公尺」和事實裡的「8 月」不是同一件事。
_CLASSIFIERS = re.compile(r"(?<=[0-9])(?:多|餘|幾)?(?:個|名|位|人|件|條|艘|台|座|架|場|家|國|次)$")


def _amount_key(amount: str) -> str:
    """「一萬四千個」→「14000」、「三千五百公尺」→「3500公尺」、「兩百五十多個」→「250」。"""
    key = _digits(amount)
    key = _CLASSIFIERS.sub("", key)
    return re.sub(r"(?<=[0-9])(?:多|餘|幾)(?=[^\W0-9])", "", key)


def _has_number(normalised: str, amount: str) -> bool:
    """`amount` 的數（連有意思的單位）有沒有出現在已經 `_digits()` 過的文字裡。
    「14000」對得上「14000名居民」也對得上「14,000 residents」；「8公尺」對不上「8 月」。"""
    key = _amount_key(amount)
    if not re.search(r"[0-9]", key):
        return True                                  # 抓不出數就不算數字
    tail = r"(?![0-9])" if key[-1].isdigit() else ""
    return re.search(rf"(?<![0-9.]){re.escape(key)}{tail}", normalised) is not None


def _facts_text(topic: str) -> str:
    """這個題目所有事實的文字接成一條，給「新的數字」那一項比對。

    只在有可疑數字的時候才讀（題目檔幾百 KB，`measure()` 一份文案要跑幾十次）。
    """
    if not topic:
        return ""
    # 直接讀題目檔裡的事實（`topic.peek()` 有快取、`facts_offered()` 是模型看到的那幾則）。
    # 第一版走 `brief.sheet()` —— 那一支為了組整份素材表還會抽一次情境影片，一題 0.2 秒，
    # 而這道門 53 份文案每份都問一次（2026-10-04 量的：1.8 秒）。
    try:
        from core import topic as topic_module                  # noqa: PLC0415
        rows = topic_module.facts_offered(topic_module.peek(topic)) or []
    except Exception:                                            # noqa: BLE001
        return ""
    return "\n".join(str(value) for one in rows if isinstance(one, dict)
                      for value in one.values() if isinstance(value, str))


def echoed(script: dict[str, Any]) -> list[dict[str, Any]]:
    """事實說明把台詞的數字又寫了一次。

    那一行只有兩行的位置，而它的工作是**補台詞沒說的東西**。拿去重複台詞
    已經有的數字，等於那兩行沒有用 —— 觀眾剛剛才聽過。

    ## 為什麼是數字

    因為數字判得出來，而「有沒有換句話說」判不出來。2026-09-20 量的：
    改 prompt 之前 13 句裡有 5 句把台詞的數字原封再寫一次（「一千三百班」
    「六萬五千人」「二十五萬人」），而那 5 句全部是模型**為了湊滿 40 字**
    才長出來的 —— 身分解釋只要十幾個字，剩下的空間它拿台詞去填。

    改完 prompt 之後同一份骨架重跑，5 句變 0 句。但那是 A 類規則（規範寫
    出來的東西），有效不等於必然 —— 所以留一道門。

    只擋兩位數以上：「三次」「第二次」這種小數字在說明裡是語法的一部分
    （「近三年就三次」），擋了會誤傷，而它們也不佔什麼位置。

    ## 也擋一模一樣的說明

    兩句的說明一字不差，畫面上那行字就像卡住了。2026-09-21 人物那種講法
    連三句引同一則事實（F45），模型補不出新前提，照 prompt 當時寫的
    「補不出就照抄原本那一句」把事實清單上的備註抄了三次 ——
    而那一句是「旅客現場一句話，比數字更有畫面」，寫給挑事實的人看的。
    prompt 改成留空，而這裡留一道門：抄的那條路不會報錯。
    """
    faults = []
    seen: dict[str, int] = {}
    for at, line in enumerate(script.get("lines") or [], start=1):
        gist = str(line.get("gist") or "")
        if not gist:
            continue
        if gist.strip() in seen:
            faults.append({
                "line": at, "say": line.get("say", ""),
                "why": f"第 {at} 句的說明跟第 {seen[gist.strip()]} 句"
                       f"一字不差 —— 沒有新的前提就留空，不要重印一行"})
            continue
        seen[gist.strip()] = at
        said = {one for one in FIGURE.findall(str(line.get("say") or ""))
                if len(one) > 1}
        both = sorted(said & set(FIGURE.findall(gist)))
        if both:
            faults.append({
                "line": at, "say": line.get("say", ""),
                "why": f"第 {at} 句的說明又寫了一次台詞裡的"
                       f"「{'」「'.join(both)}」—— 那一行只有兩行，"
                       f"要補台詞沒說的東西"})
    return faults


def hollow(script: dict[str, Any]) -> list[dict[str, Any]]:
    """台詞短到填不滿它自己的鏡頭。

    一句給了 4.5 秒，而台詞唸完只要 1 秒 —— 剩下三秒半畫面在那裡、沒有人在
    說話。那不是「留白」，是**這一句沒有把該講的講完**。

    2026-09-19 從英文版那條路炸出來：`budget`（給模型的字數上限）拿錯單位
    （用了 `spoken_per_second` 的「拍」當字元上限），模型老實照做，回來的是
    `Seven minutes flat.`（19 個字元）填一個 4.5 秒的鏡頭。整支片十五句都
    這樣，而**八道門一道都沒響** —— 門看的是秒數對不對、有沒有出處、
    畫面挑了沒，沒有一道在問「這句話夠不夠說完一件事」。

    門檻 0.35 是量出來的，不是訂的：32 份中文文案逐句算「台詞唸完 ÷ 鏡頭
    長度」，**最低的一句是 44%**（結尾那一句最低也是 44%，所以不會誤擋
    outro 的 6.5 秒地板）。0.35 在那底下留了九個百分點。

    不擋，只出聲。這一格有正當的例外（刻意停在一張畫面上），而我只有一次
    反例 —— 訂成門要先有第二次。
    """
    least = float(rules_module.at("pace.least_filled", 0.35) or 0)
    if least <= 0:
        return []
    from core import language as language_module
    which = language_module.of_script(script)
    per = float(language_module.at(which, "pace.spoken_per_second", 4.5))
    thin = []
    for index, line in enumerate(script.get("lines") or [], start=1):
        span = float(line.get("seconds") or 0)
        if span <= 0:
            continue
        # 實拍句跳過。**那一格的空檔不是空的** —— 鏡頭的長度是那段影片的
        # 長度，而旁白沒填滿的部分是影片裡的人在把這句話講完，那正是用實拍
        # 的理由（`shorts.clip_cut()`：一段沒有聲音的新聞片段就是一張會動的
        # 照片，它唯一勝過靜照的地方是有人在講話）。
        #
        # 這道門量的是「台詞有沒有把該講的講完」，而它隱含一個前提：鏡頭多長
        # 是台詞決定的。那對卡片和照片成立，對實拍不成立 —— 0.35 這個門檻也
        # 是量 32 份**沒有這條路**的中文文案來的。
        if is_clip(line):
            continue
        said = spoken_length(str(line.get("say") or "")) / per
        if said / span < least:
            thin.append({"line": index, "say": str(line.get("say") or "")[:30],
                         "why": f"唸完只要 {said:.1f} 秒，而這一格有 "
                                f"{span:.1f} 秒（{said / span:.0%}）"})
    return thin

def clipped(script: dict[str, Any]) -> list[dict[str, Any]]:
    """Lines whose caption will not fit, with what would be dropped.

    `wrap` breaks a line into at most three rows and returns those rows; a
    line too long for three rows loses its tail, and the loss appears only in
    the burnt-in frame. Nothing called this for months. It is a gate now --
    currently zero across all nine scripts, because the thirteen-character
    rule is enforced while the words are written, which is the whole argument
    for putting rules where the writing happens.
    """
    from core import language as language_module
    from core import rules as rules_module
    home = language_module.of_script(script) == language_module.HOME
    # **只問畫得出來的那幾句。**
    #
    # 字幕早就不是燒 `say` 了：`narration.flow` 開著的時候整篇一次唸成一條
    # 音軌，字幕跟著唸的那一版（`read`）走，而且由 `flow.caption_cues()`
    # 照標點和 `caption.per_row` 切成一節一節 —— **每一節生出來就不可能超過
    # 一行的上限**，所以實拍那幾句的 `say` 根本沒有上畫面。
    #
    # 2026-09-25：這道門擋下一支片，說第 7 句「會被字幕區截掉」十個字。
    # 那一句是實拍（`clip: C51`），觀眾看到的是 `read` 切出來的字幕，
    # 那十個字一個都沒少。我照它說的去改 `say`，`resaid` 立刻叫
    # （「台詞改過、口說稿還是舊的」）—— 對的，因為我改的是一個沒有人看的欄位。
    #
    # 卡片那幾句不一樣：`say` 會變成卡片的標題（`unsigned` 要求它逐字出現在
    # `title` 結尾），那是真的畫出來的字。所以流著壓的時候只問卡片。
    # 關掉 `flow` 的舊壓法是每一頁燒 `say`，那時候全部都要問。
    flowing = bool(rules_module.at("pace.narration", False)
                   and rules_module.at("narration.flow", False))
    over = []
    for index, line in enumerate(script.get("lines") or [], start=1):
        # **流著壓的時候只問結尾卡。** 只有結尾卡的標題照抄台詞（`unsigned`）；其他卡片上的字是
        # 另外寫的短句，台詞走字幕、照口說稿一節一節切。2026-10-01 T25 第 8 句：卡上寫的是
        # 「這次的味道，變了／恐怖」，一個字都沒被切，這道門卻因為台詞長而擋下，那張卡被換成照片。
        if flowing and not (drawn(line) and is_outro(line)):
            continue
        rows = rows_of(script, line.get("say", ""))
        # 中文沒有空白，接回去就是原句；英文是照單字折的，接回去要補空白。
        shown = "".join(rows) if home else " ".join(rows)
        if shown != line.get("say", ""):
            over.append({"line": index, "say": line["say"],
                         "lost": line["say"][len(shown):]})
    return over


# 文案的主鍵：`D3`，而檔名就是 `D3-裝飾`。
#
# 跟題目不一樣的地方：題目要留住「用名稱查」（網址、指令列、人嘴巴講的都是
# 名稱），所以名稱和檔名要有一份對照。文案沒有那個包袱 —— 它的名字本來就是
# 檔名，所以把 PK 放進名字裡就結束了，不用反查。
#
# 順手解掉 `-2`、`-3` 那個流水號：號碼永不重複，撞名這件事不存在了。
# 連帶 `taken()` 那個「文案刪了成片還在、下次壓片把它換掉」的洞也一起消失。
# 文案的主鍵是 `D1`，而且**是那個題目裡的第幾份** —— 跟 F／S／R／P 一樣，
# 不是全域的。所以完整的身分是 `T11:D1`，檔名也要帶上題目：
#
#     scripts/T11-D1-AfD-勝選掀德國反-extend.json
#             └┬┘ └┬┘ └──────┬──────┘ └──┬─┘
#              │   │         │           片型
#              │   │         題目名字的前 10 字（裝飾，沒有程式在讀）
#              │   這一題的第幾份文案
#              哪一個題目
#
# 計數器在題目檔的 `next.D`，跟那一題的素材放在一起 —— 所以不用掃 trash：
# 刪掉一份文案不會讓計數器倒退。
SLOT = re.compile(r"(T\d+)-(D\d+)(?:-(.*))?$")
DECOR_CHARS = 40


def new_name(topic: str, house: str) -> str:
    """發一個號，回傳這份新文案的檔名。**會寫進題目檔**（計數器加一）。"""
    from core import keys as keys_module
    from core import topic as topic_module
    name = topic_module.name_of(topic)
    pile = topic_module.load(topic)
    pk = keys_module.issue("文案", pile)
    topic_module.save(name, pile)
    # 空白換成減號，理由跟 `topic._decor()` 一樣：檔名要在指令列上好打。
    decor = re.sub(r"[/\\\s]+", "-", f"{name[:10]}-{house}").strip("-")
    return f"{topic_module.pk_of(topic)}-{pk}-{decor[:DECOR_CHARS].strip('-')}"


def path_for(name: str) -> Path:
    """那份文案的檔案。**題目是一層目錄**：

        身分（字串）  T11-D1-AfD-勝選掀德國反-extend
        檔案          scripts/T11/D1-AfD-勝選掀德國反-extend.json

    名字本身**不帶斜線**，目錄是從它算出來的。帶斜線的話會壞掉的是網址：
    `/media/card/{script}/{card}` 的 `{script}` 是一個路徑段，裡面多一個斜線
    就拆成兩段、路由對不上。所以身分保持扁平，只有磁碟上分資料夾。
    """
    if "/" in name or "\\" in name or name in (".", ".."):
        raise ValueError("文案名稱不能有斜線")
    if (hit := SLOT.match(name)):
        return SCRIPT_DIR / hit.group(1) / f"{name[len(hit.group(1)) + 1:]}.json"
    return SCRIPT_DIR / f"{name}.json"      # 沒有 T 前綴的（手動命名的）放頂層


def tighten(script: dict[str, Any]) -> list[dict[str, Any]]:
    """把片長對齊上限 —— **多了收回來，少了補上去。** 就地改，回報動了哪幾句。

    ## 少了也要補（使用者 2026-09-21）

    「我們的賣點就是一分鐘新聞，少一秒都不行。」

    在那之前這一支只往下：超了就擠，短了什麼都不做。而短是會發生的 ——
    在 `/passages` 上把一段影片裁短 1.4 秒，整支片就變成 58.6 秒，**而畫面上
    沒有任何地方會說**。58.6 秒和 60 秒在 `/scripts` 上長得一模一樣，跟
    「靜靜回報零」是同一類。

    補的方式是**平均分給非實拍的那幾句**（使用者指定）：那 1.4 秒攤在八頁上
    是一頁多 0.18 秒，看不出來；集中在一頁就是一頁多停一秒半，看得出來。

    ## 一視同仁：均分的是多出來的那些，不是總長

    使用者 2026-09-21：「即便一開始每頁秒數可能有餘裕、可能沒有，但是一旦
    進去互相幫助補長短的階段，就是一視同仁，大家均分責任。」

    所以**不看誰本來分到多少**，只看兩件事：這一頁唸完要多久（地板），以及
    全片還剩多少可以分。剩下的除以頁數，每一頁加一樣多。

    ```
    每一頁的秒數 = 自己的地板 + （剩下的 ÷ 非實拍的頁數）
    ```

    均分的是**餘裕**不是總長，所以字多的那一頁還是比較久（它的地板高）——
    一視同仁指的是「多出來的大家分一樣」，不是「每頁一樣長」。

    上一版是「補的時候均分、收的時候按鬆的比例」，那讓同一頁的秒數來回幾次
    之後離分配值越來越遠，而檔案上只有一個裸數字，說不出它怎麼來的。改成
    重算之後那個問題消失了，也就不用記帳。

    `spine` 分秒數是**分配**，而分配一定有殘值：第 1 句 4.80 而念完只要
    4.15、第 12 句 3.10 而念完只要 2.44。一句多 0.1 到 0.6 秒，十一句加起來
    2.88 秒 —— 足夠吸收「調長兩段影片」多出來的 1.95 秒，而**一個字都不用改**。

    `spine` 分秒數是**分配**，而分配一定有殘值：第 1 句 4.80 而念完只要
    4.15、第 12 句 3.10 而念完只要 2.44。一句多 0.1 到 0.6 秒，十一句加起來
    2.88 秒 —— 足夠吸收「調長兩段影片」多出來的 1.95 秒，而**一個字都不用改**。

    2026-09-20 的狀況：使用者在 `/passages` 上把兩段拉長（切得不準），片長
    59.85 → 61.95。上一版的做法是直接放寬上限，而那讓片子一點一點變長。

    ## 擠不壞

    `line_seconds()` 是 `max(存的值, 念得完)`，所以就算這裡寫 0，讀出來還是
    地板。**收得太多不會讓字念不完** —— 這一支能造成的最壞後果是「沒收夠」。

    ## 收誰

    ```
    收    照片、卡片、情境影片：秒數是分配來的
    不收  實拍句：長度跟著那一段影片走（見 `line_seconds()`）
    不收  最後一句：它的地板是 ending.seconds，本來就沒有鬆
    ```

    按各句**鬆的比例**分攤，不是平均砍 —— 平均砍會讓鬆 0.06 秒的那一句先
    撞到地板，然後剩下的差額沒有人吸收。

    ## 代價，明說

    存起來那個數字的正當用途是「這一句要在畫面上多停一會兒」，而程式分不出
    「這 0.65 秒是刻意留的」還是「是分配的殘值」。所以這一支會吃掉刻意的停頓
    —— 只在超長的時候吃，吃多少回報出來，不安靜發生。
    """
    # **另一版自己算。**（使用者 2026-09-21：「英文自己算，不能合併算吧，
    # 都逼近 60 秒就好」。）
    #
    # 本來這裡擋著 `twin_of`，理由是「秒數是共用的那幾格之一，各自擠會擠出
    # 不同的數字」。那個理由在「從現在的值加減」的年代成立，而現在是重算 ——
    # 兩版的地板本來就不一樣（英文唸同一件事比較久），跟著母片走的結果是
    # 英文版被墊高成 60.60 秒，**而賣點是一分鐘**。
    #
    # 代價明說：兩版的 `seconds` 會不一樣，`twin.fingerprint()` 把它算在
    # 共用的那幾格裡。那個指紋是拿來問「母片改了沒」的（存的是母片的），
    # 所以這件事不會讓它誤判；真正分岔的是「同一句在兩版停多久」——而那本來
    # 就該不一樣，因為要唸的字不一樣。
    limit = limit_of(script)
    lines = script.get("lines") or []
    if not lines:
        return []
    over = measure(script)["seconds"] - limit
    if abs(over) <= SLACK_SECONDS:
        return []
    from core import language as language_module
    which = language_module.of_script(script)
    # 實拍句的長度要現查那一段現在多長，所以這裡要知道題目（見 `measure()`）。
    topic = str(script.get("topic") or "") or None
    # 動得了的：非實拍（長度跟著段落走）、非最後一句（地板是 ending.seconds）
    movable = [index for index in range(len(lines) - 1)
               if not is_clip(lines[index])]
    if not movable:
        return []
    was = {index: float(lines[index].get("seconds") or 0) for index in movable}
    # **整個重算，不是從現在的值加減。**
    #
    # 使用者 2026-09-21：「只要有頁數變動都可以重算」「把每張卡片多餘的均分
    # 出來補，不能只從單一張補」。
    #
    # 從現在的值加減的版本有兩個毛病：補的時候均分、收的時候按比例，來回幾次
    # 之後每一頁離「分配值」越來越遠，而檔案上只有一個裸數字，說不出它是
    # spine 分的、補上去的、還是收回來的。重算之後那個問題消失了 ——
    # **同樣的輸入永遠得到同樣的結果**，跟調過幾次無關，所以也不用記帳。
    #
    #     固定的   實拍句（長度＝段落，現查）＋ 最後一句（ending.seconds）
    #     剩下的   上限 − 固定的
    #     每一頁   自己的地板（唸得完／看完說明／least_seconds 取最慢）
    #     多出來的 剩下的 − 地板加總 → 均分給每一個非實拍頁
    floors = {index: pace_seconds(lines[index], False, which) for index in movable}
    fixed = sum(line_seconds(line, index == len(lines) - 1, which, topic)
                for index, line in enumerate(lines) if index not in floors)
    spare = limit - fixed - sum(floors.values())
    if spare < 0:
        return []                     # 光是地板就裝不下，交給 grow_limit()
    each = spare / len(movable)
    for index in movable:
        lines[index]["seconds"] = round(floors[index] + each, 2)
    # **落在整數上。** 上面每一句各自 round 到小數兩位，八句加起來的零頭
    # 可以差到 0.04 秒 —— 而「一分鐘新聞」的賣點是分鐘，不是「大約一分鐘」。
    # 剩下的零頭全部丟給還有餘裕的那一句（補的時候是最長的那一句）。
    left = round(limit - measure(script)["seconds"], 2)
    if abs(left) > 0.004:
        pick = max(movable, key=lambda index: (
            float(lines[index]["seconds"])
            - pace_seconds(lines[index], False, which)) if left < 0
            else float(lines[index]["seconds"]))
        floor = pace_seconds(lines[pick], False, which)
        lines[pick]["seconds"] = round(
            max(floor, float(lines[pick]["seconds"]) + left), 2)
    told = []
    for index in movable:
        now = float(lines[index]["seconds"])
        if abs(now - was[index]) > 0.005:
            told.append({"line": index + 1, "was": was[index], "now": now,
                         "say": str(lines[index].get("say") or "")[:20]})
    return told


def settle_film(script: dict[str, Any], ask: bool = False,
                say=None) -> dict[str, Any]:
    """壓片之前定案：秒數、片長上限、連續卡片共用的底。**就地改，回報動了什麼。**

    這三件事以前散在兩個時間點 —— 秒數在存檔的時候擠、底在壓片的時候挑。
    結果是**底那個決定沒有人看得到**：卡片上寫著 `V88`，成片裡是 `V87`，
    而畫面上沒有任何地方說。使用者 2026-09-20：「你應該跟調整時間再一起，
    這兩個在正式壓片前都應該看到。」

    收在同一步的另一個好處是順序固定：擠完秒數才算得出那一段總共幾秒，
    而那個數字決定底要多長。分兩個時間點做，就是等它們哪天用不同的秒數。

    回傳的那一份就是要給人看的：

        tightened  哪幾句被收了多少秒
        grew       片長上限從幾拉到幾（擠不回來才會有）
        grounds    哪幾段共用哪一支底，以及跟卡片上寫的一不一樣

    `ask=True` 才會問模型挑底（`broll.ask_ground()`）—— **只有文案第一次
    寫完的時候**。之後每一次定案（存檔、調過切點）都只讀存下來的那一支，
    因為這一段的規矩是不叫模型（`docs/POST.md`），而重問一次要花錢、
    答案還可能不一樣。
    """
    took = tighten(script)
    grew = grow_limit(script)
    grounds = assign_grounds(script, ask=ask, say=say)
    return {"tightened": took, "grew": grew, "grounds": grounds}


def assign_grounds(script: dict[str, Any], ask: bool = False,
                   say=None) -> list[dict[str, Any]]:
    """連續卡片那幾段共用的底，寫進卡片。就地改，回報每一段挑了什麼。

    寫進 `card["bg_run"]`／`card["bg_begin"]`，**不覆蓋 `bg_stock`** ——
    那一欄是模型寫的，覆蓋掉之後就分不出「這是模型挑的」還是「上一次程式
    挑的」，而下一次定案會把自己上次的答案當成模型的意見。

    壓片只讀 `bg_run`（沒有才退回 `bg_stock`），所以成片跟這裡定案的一致。

    `ask=True` 的時候真的問模型（看得到畫格、寫得出理由），**只在文案第一次
    寫完時**。其餘每一次都讀存下來的那一支 —— 存的那一支還在、還夠長就用，
    不然才重挑。
    """
    lines = script.get("lines") or []
    # **還沒配畫面就不要挑。**
    #
    # `writer.take()` 每一步結束都會落地一次，而在 `shots` 跑完之前每一句
    # 都沒有 `show` —— `card_runs()` 因此把整支片當成一大段連續卡片，然後
    # 去問「這一段該墊哪一支」。2026-09-20 實測：`lines` 之後就問了兩次，
    # 各花一百多秒，而那時候一張卡都還沒有。
    if not has_shots(script):
        return []
    got = shared_ground(measure(script), ask=ask, topic_name=str(
        script.get("topic") or ""), say=say)
    out = []
    for at, line in enumerate(lines, start=1):
        card = line.get("card")
        if not isinstance(card, dict):
            continue
        if at not in got:
            card.pop("bg_run", None)
            card.pop("bg_begin", None)
            continue
        code, begin = got[at]
        card["bg_run"] = code
        card["bg_begin"] = round(begin, 2)
        out.append({"line": at, "code": code, "begin": round(begin, 2),
                    "was": str(card.get("bg_stock") or ""),
                    "swapped": code != str(card.get("bg_stock") or "")})
    return out


def followers(name: str, script: dict[str, Any]) -> list[dict[str, Any]]:
    """從這一份長出去的那幾版（英文版…），把改過的秒數帶著它們一起走。

    母片被 `tighten()` 或 `grow_limit()` 動過之後一定要叫這一支，不然那幾版
    會被 `stale` 擋住 —— 而人看到的是「我只是調了一下切點，英文版就紅了」。

    只搬秒數。其餘共用的那幾格（引哪則事實、配哪張圖）一旦不一樣，
    `twin.follow()` 會拒絕並回報「要重跑 make_twin.py」：那些改動會改變
    那一版該說什麼，不是搬個數字就好。
    """
    from core import twin as twin_module
    out = []
    for other in names():
        if other == name:
            continue
        try:
            found = load(other)
        except Exception:                                         # noqa: BLE001
            continue
        if str((found.get("twin_of") or {}).get("name") or "") != name:
            continue
        moved = twin_module.follow(found, script)
        if moved:
            save(other, found)
            out.append({"script": other, "moved": moved})
    return out


def grow_limit(script: dict[str, Any]) -> dict[str, float] | None:
    """片長超過上限的時候，把**這一支自己的**上限拉到裝得下。就地改。

    回 `{"was": 60.0, "now": 62.0}`，沒動就回 `None`。

    使用者 2026-09-15：「如果字數增加太多，應該增長影片長度」。秒數是從內容
    算出來的 —— 字多了就是要念比較久，實拍那一段調長了就是要播比較久 ——
    而「念不完」「播不完」才是壞掉的片。

    **只往上，不往下。** 上限是「最多多長」，內容變短不該把天花板一起壓下來。

    改的是這一支的 `limit_seconds`，不是 `rules.json` 的共用值：一份文案被
    它寫的時候那個長度綁住，而那正是 `limit_of()` 存在的理由。

    **這一支不負責講出來。** 回傳值就是要講的話，而呼叫的人才知道講給誰聽
    （網頁、壓片的進度、還是收集的警告欄）—— 但一定要講：安靜地放寬一道門，
    跟關掉它沒有兩樣，而畫面上那個「60s」變成「62s」沒有人會注意到。
    """
    import math
    # **整篇一次唸的壓法下不放寬**（`narration.flow`）：頁長照錄音、不照這裡加的秒數，而這裡加的是
    # spine 分的秒數（含「說明要讀幾秒」的地板）。2026-10-02 T20-D7：spine 秒數被地板撐到 60，上限跟著
    # 被拉成 60，補救就照 63.4 秒的成片判、只加速到 1.1 倍就停 —— 成片 64 秒還說沒超長。
    if rules_module.at("pace.narration", False) and rules_module.at("narration.flow", False):
        return None
    was = limit_of(script)
    measured = measure(script)
    now = measured["seconds"]
    # **「算不算太長」只問一支**（`runs_over()`，也就是 `over` 那道門問的那一支）。
    #
    # 這裡本來用 `SLACK_SECONDS`（一格畫面，0.033 秒），而那道門允許的是
    # 一格**加上** `length.over` 那個百分比 —— 60 秒的片是 0.643 秒。兩個
    # 數字差二十倍，症狀是一支 60.2 秒、門明明過得了的片被拉高成 61 秒。
    #
    # 放寬上限是為了「不然這支片壓不出來」。門都過了的片不需要被放寬。
    if not runs_over(measured):
        return None
    grew = float(math.ceil(now))
    script["limit_seconds"] = grew
    return {"was": was, "now": grew}


def names() -> list[str]:
    """所有文案的身分字串。掃頂層和題目那一層，兩種擺法都認得。"""
    if not SCRIPT_DIR.is_dir():
        return []
    found = [path.stem for path in SCRIPT_DIR.glob("*.json")]
    found += [f"{path.parent.name}-{path.stem}"
              for path in SCRIPT_DIR.glob("*/*.json")]
    return sorted(found)


def taken(name: str) -> bool:
    """這個名字有沒有人在用 —— 文案**或成片**。

    改用 D 編號之後這件事理論上不會發生（號碼永不重複），但留著當防線：
    它擋的那個洞是「文案被刪掉而成片還在，下一次壓片把那支片換掉」，
    而那支片沒有任何地方留著備份。
    """
    if SCRIPT_DIR.is_dir() and path_for(name).is_file():
        return True
    films = ROOT / "assets" / "shorts"
    return films.is_dir() and (films / f"{name}.mp4").is_file()


def load(name: str) -> dict[str, Any]:
    path = path_for(name)
    if not path.is_file():
        raise FileNotFoundError(f"找不到文案 {name}")
    return json.loads(path.read_text(encoding="utf-8"))


def save(name: str, script: dict[str, Any]) -> Path:
    path = path_for(name)
    # 建到 `path` 的爸爸，不是 SCRIPT_DIR —— 題目是一層目錄，第一份文案存的
    # 時候那個目錄還不存在。
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(script, ensure_ascii=False, indent=2),
                    encoding="utf-8")
    return path


def belongings(name: str) -> list[Path]:
    """這份文案**獨佔**的每一樣東西 —— 刪掉它、搬走它的時候要一起帶走的。

    不含題目底下的素材（照片、影片、段落）：那些跟同一題的其他文案共用，
    動不得。這裡只列名字裡帶著這份文案的。

    ## 為什麼是一支

    2026-09-21 刪三份廢稿，留下三個 `assets/cards/<文案>-cover/` ——
    `server.delete_script()` 自己寫了一份清單（文案檔、卡片目錄、
    `shorts/<名字>.*`、`shorts/.<名字>/`），而 `topic.everything_for()`
    早就有一份完整的。**兩個地方回答同一個問題，短的那一份會漏**，而且
    漏了不報錯：刪除回報「moved 2」，看起來成功。

    短的那份漏了三樣：封面卡的目錄（名字是現拼的 `<名字>-cover`）、重壓
    留下的 `-v2`／`-v3`（glob `<名字>.*` 的點號對不上減號）、旁白目錄。

    ## 為什麼不用 glob 掃前綴

    `T15-D1` 是 `T15-D12` 的前綴。`glob(f"{name}*")` 刪 D1 會一起帶走
    D12、D14、D17、D18 —— 這個專案的「身分」那一類錯（見 CLAUDE.md）。
    所以每一個名字都寫明，不靠前綴比對。

    回傳存在的那些（不存在的不列），順序是「文案檔在最前面」。
    """
    from core import build as build_module
    from core import cards as cards_module
    from core import voice as voice_module
    # 成片和它旁邊的每一個檔（`build.beside()` 長出來的：接觸表、上片文字、`.youtube.json`、
    # `.pages.jpg`…），**每一版都算**：檔名是「文案名」或「文案名-v數字」再接一個點。
    # 本來一個一個寫（只寫了第一版的接觸表和上片文字），2026-10-09 刪神鬼傳奇 13 份文案，
    # `-v2`／`-v3` 旁邊那幾個和 `.youtube.json`、`.pages.jpg` 九個檔留在原地。照檔名規則比，
    # 不是照前綴 —— `T15-D1.` 對不上 `T15-D12.`。
    beside = re.compile(rf"{re.escape(name)}(-v\d+)?\.[^/]+")
    films = sorted(one for one in build_module.OUT_DIR.iterdir() if beside.fullmatch(one.name))
    owned = [path_for(name),
             *films,
             build_module.OUT_DIR / f".{name}",        # 一格一格壓好的鏡頭
             cards_module.CARD_DIR / name,
             cards_module.CARD_DIR / f"{name}-cover",  # 封面卡，另一個資料夾
             cards_module.CARD_DIR / f"{name}-cover-alt",  # 第二份封面
             voice_module.WHERE / name]
    return [one for one in owned if one.exists()]


def for_topic(topic: str) -> list[str]:
    """The scripts written from this topic.

    Derived rather than recorded. The topic file carried a `scripts` list that
    nothing wrote to, so four finished scripts existed on disk and the page
    showed none of them -- the link ran one way, from script to topic, and the
    other direction was a copy somebody was supposed to keep up to date.

    Two places holding one fact is the same fault that had a threshold written
    into both the code and a prompt. Reading it off the scripts themselves
    cannot drift.
    """
    from core import topic as topic_module
    want = topic_module.pk_of(topic)
    found = []
    for name in names():
        try:
            # 兩邊都換成主鍵再比。呼叫的人傳的是名稱（網頁、指令列都是），
            # 而文案存的是主鍵 —— 直接比會一份都找不到，而「這個題目沒有
            # 文案」和「找不到」在畫面上一模一樣。
            if topic_module.pk_of(topic_of(name)) == want:
                found.append(name)
        except (ValueError, json.JSONDecodeError, FileNotFoundError):
            continue
    return found


# 文案名 → (檔案戳記, 它的 topic 欄位)。題目清單對 22 題各問一次「哪幾份是我的」，
# 每次重讀 53 份 JSON 就是 1166 次讀檔（2026-10-04 量的：2 秒裡的 1 秒）。
_TOPIC_OF: dict[str, tuple[tuple, str]] = {}


def topic_of(name: str) -> str:
    """這份文案的 `topic` 欄位（主鍵）。檔案沒變就不重讀。"""
    path = path_for(name)
    got = path.stat()
    stamp = (got.st_mtime_ns, got.st_size)
    known = _TOPIC_OF.get(name)
    if known and known[0] == stamp:
        return known[1]
    value = str(json.loads(path.read_text(encoding="utf-8")).get("topic") or "")
    _TOPIC_OF[name] = (stamp, value)
    return value


def film_time(name: str) -> int:
    """這份文案壓出來的片子的時間，沒壓過回 0。

    問檔案，不問任何存下來的旗子。成品的路徑由 `build.OUT_DIR` 決定，
    **跟 `build()` 寫出去的是同一個常數** —— 自己拼一次 `assets/shorts/…`
    就是這個專案掃過三次的那種「現拼的字串」，改路徑的時候搜函式名搜不到。

    回時間而不是 True／False：清單上要分得出「昨天壓的」和「文案改過之後
    還沒重壓」，而那需要兩個時間相比。
    """
    from core import build as build_module
    # **最新那一版的時間**。不帶版號的檔名永遠是第一次壓的，拿它去比就會
    # 說「壓完之後改過了」—— 而其實剛剛才重壓過（見 `build.latest_film()`）。
    spot = build_module.latest_film(name)
    try:
        return int(spot.stat().st_mtime) if spot else 0
    except OSError:
        return 0


def has_shots(script: dict[str, Any]) -> bool:
    """這一份挑過畫面了沒有。

    **看內容，不看它宣稱走哪一條路。** 文案存著 `answered.way`（"full"、
    "no_shots"…），但那是「本來打算跑幾步」——跑到一半死掉的那一份照樣寫著
    "full"，而磁碟上只有台詞。走過 shots 那一步的證據是每一句身上多出來的
    `show`／`pic`／`clip`，那是騙不了的。

    `no_shots` 這條路（骨架 → 台詞 → 修，停在挑畫面之前）就是靠這一支被
    認出來的，文案頁那顆「補畫面」才知道要不要出現。
    """
    return any(one.get("show") or one.get("pic") or one.get("clip")
               for one in (script.get("lines") or []))


def publish_title(script: dict[str, Any]) -> str:
    """上片要用的標題。**組出來的，不是另外問一次。**

    封面的主標製造懸念、副標交代是哪一件事 —— 那正好是動態牆和搜尋需要的
    兩半，所以直接接起來，星號拿掉：

        *一毫秒*全國停飛 ＋ 英國空管癱瘓的兩天
        → 一毫秒全國停飛——英國空管癱瘓的兩天

    為什麼不問模型：它會寫出一句「接近但不同」的標題，而封面上印的是另一句。
    這個專案在結尾卡上踩過同一個坑 —— **要模型複述一句話是機率，把那一句貼
    過去是必然**。而且封面改了，這裡自動跟著改。
    """
    from core import cards as cards_module
    cover = script.get("cover")
    if not isinstance(cover, dict):
        return ""
    head = cards_module.cover_marked(str(cover.get("tagline") or ""))[0].strip()
    tail = str(cover.get("under") or "").strip()
    if not head:
        return tail
    if not tail:
        return head
    from core import language as language_module
    dash = " — " if language_module.of_script(script) != language_module.HOME \
        else "——"
    return f"{head}{dash}{tail}"


def publish_sources(script: dict[str, Any]) -> list[tuple[str, int]]:
    """這支片引到哪幾家媒體、各幾則。**查出來的，不是寫出來的。**

    路徑：每一句的 `from`（事實編號）→ 那則事實的 `source` → 題目的來源
    清單 → 媒體名。中間每一段都已經存在，只是從來沒有人把它接到說明欄。

    為什麼不問模型：它會漏、會編、會寫成「綜合外電報導」。而出處正是
    `uncredited` 那道門守了半年的東西 —— 在說明欄把它丟掉，等於前面白守。
    """
    from collections import Counter
    from core import topic as topic_module
    name = str(script.get("topic") or "")
    if not name:
        return []
    try:
        pile = topic_module.load(name)
    except Exception:                                          # noqa: BLE001
        return []
    facts = {str(one.get("pk")): one for one in topic_module.facts_of(pile)}
    where: dict[str, dict[str, Any]] = {}
    for group in (pile.get("sources") or {}).values():
        for one in (group or []):
            if isinstance(one, dict) and one.get("pk"):
                where[str(one["pk"])] = one
    seen: Counter = Counter()
    for line in script.get("lines") or []:
        fact = facts.get(str(line.get("from") or ""))
        if not fact:
            continue
        outlet = str((where.get(str(fact.get("source") or "")) or {})
                     .get("outlet") or "").strip()
        if outlet:
            seen[outlet] += 1
    return seen.most_common()


def publish_source_line(script: dict[str, Any]) -> str:
    """資料來源那一行（「Fox News（2）、CNN、…」）。說明欄文字檔（`publish_text()`）和
    上片的 JSON（`publish.youtube()`）**問同一支**，不各拼一份。沒有來源回空字串。"""
    from core import language as language_module
    rows = publish_sources(script)
    if not rows:
        return ""
    if language_module.of_script(script) == language_module.HOME:
        return "、".join(f"{name}（{many}）" if many > 1 else name for name, many in rows)
    return ", ".join(f"{name} ({many})" if many > 1 else name for name, many in rows)


def publish_text(script: dict[str, Any]) -> str:
    """貼上去就能用的那一份：標題、說明、資料來源。

    **三樣分開三個來源**：標題組出來、說明是模型寫的、來源查出來。寫成一個
    檔案是因為上片的時候要複製貼上，而在畫面上要看得到 —— 一份只存在記憶體
    裡的東西，等於沒有。
    """
    from core import language as language_module
    which = language_module.of_script(script)
    zh = which == language_module.HOME
    out = [("標題" if zh else "Title") + "\n" + publish_title(script)]
    out += publish_sections(script, headed=True)
    return "\n\n".join(out) + "\n"


def publish_sections(script: dict[str, Any], headed: bool) -> list[str]:
    """標題以外的幾段：說明、資料來源、音樂和圖示的出處。`headed` 是要不要在前兩段加小標。
    上片文字檔（`publish_text()`，有小標）和 YouTube 說明欄（`publish.description_of()`，沒有）問同一支。"""
    from core import language as language_module
    which = language_module.of_script(script)
    zh = which == language_module.HOME
    out: list[str] = []
    blurb = str((script.get("publish") or {}).get("blurb") or "").strip()
    if blurb:
        out.append(((("說明" if zh else "Description") + "\n") if headed else "") + blurb)
    # 長片的預告：完整那支的網址（`publish.long`）。不寫進模型的那段話裡 —— 那段是模型產出，
    # 網址是人給的，分開一格才不會重寫說明時被洗掉（2026-10-18 T47 預告）
    if (link := str((script.get("publish") or {}).get("long") or "").strip()):
        out.append(("完整長片：" if zh else "Full video: ") + link)
    # 資料來源（`publish_source_line()`）**不放**（使用者 2026-10-09：「說明不要寫出處」）。畫面上每一頁
    # 已經燒著出處；說明欄留給那段話和授權條款要求的音樂、圖示出處。
    # 背景音樂的出處。**兩種語言同一段字**，因為那是授權條款要求的歸屬，不是
    # 說給觀眾聽的話 —— 翻譯它等於改掉它。也不另外加「音樂」那一行標題：
    # 使用者給的那一段自己就以 `Music:` 開頭，再包一層就變成兩個標題。
    #
    # 這裡直接問 `rules.music_credit()`，跟壓片那一步問的是同一支：說明欄寫
    # 的出處和成片裡混的曲子，不能是兩個地方各自決定的。
    if (credit := rules_module.music_credit()):
        out.append(credit)
    # 圖解用的圖示（Font Awesome，CC BY 4.0）：片子裡有圖解才標，跟音樂一樣照抄同一段字。
    from core import diagrams as diagrams_module
    if (credit := diagrams_module.credit_for(script)):
        out.append(credit)
    return out


def listing(topic: str | None = None) -> list[dict[str, Any]]:
    """清單上每一份文案一行。**只算算術，不跑門**（`arithmetic()`）—— 清單印的是秒數、
    字數、幾句、幾句沒來源，門的結果一格都沒印，而門佔量測九成的時間（2026-10-04）。
    門等點開那一份才跑。`topic` 給了就只列那一題的（題目頁用），其他的連檔案都不讀。
    """
    # Archived follows the topic and is not stored on the script. A pile put
    # out of the way takes its scripts with it -- and the one thing this
    # project keeps relearning is that a second copy of a derivable fact
    # drifts: `pile["scripts"]` sat at [] for weeks while ten scripts existed.
    #
    # Read once here rather than per script, because a topic file is JSON on
    # disk and there can be hundreds of scripts.
    from core import topic as topic_module
    filed = set()
    for one in topic_module.names():
        try:
            if topic_module.peek(one).get("folded"):
                filed.add(one)
        except (ValueError, FileNotFoundError, json.JSONDecodeError):
            continue
    want = topic_module.pk_of(topic) if topic else None

    found = []
    for name in names():
        try:
            if want is not None and topic_module.pk_of(topic_of(name)) != want:
                continue
            script = load(name)
        except (json.JSONDecodeError, OSError):
            continue
        sums = arithmetic(script)
        # 文案存的是題目的主鍵（T10），畫面上要的是名字。在這裡換掉，不要
        # 讓每一頁各自去查 —— 那是同一件事的第 N 份。
        who = topic_module.name_of(script.get("topic", ""))
        found.append({
            "name": name,
            "topic": who,
            # 主鍵也送，給要組路徑或比對的地方用（例如段落檔在
            # `assets/passages/T10-裝飾/`，而那個資料夾名不是題目的名字）。
            "topic_pk": script.get("topic", ""),
            "pk": script.get("pk", ""),
            # Which shape it is. Listed, not only shown once a script is open:
            # the difference between an argument and a story is the first thing
            # anybody needs to know about one, and it decides what every other
            # number on the card means.
            "format": script.get("format", "argue"),
            # YouTube 分類（`publish.category`，`youtube.categories` 的編號）。題目頁每一份文案旁邊印出來
            # （使用者 2026-10-09：「把這個資訊放在 web 題目那裡」）；空字串＝還沒選，上傳前的檢查會擋。
            "category": str((script.get("publish") or {}).get("category") or ""),
            # 給頁面印的名字，從 `youtube.categories` 那張表取（「27 教育：歷史…」取冒號前），頁面不抄第二份
            "category_name": str((rules_module.at("youtube.categories", {}) or {}).get(
                str((script.get("publish") or {}).get("category") or ""), "")).split("：")[0],
            # 哪一種講法（同一個片型裡的：時間線／現場／謎題／對比／人物）。
            # **宣告了用宣告的，沒宣告就看角色認得出來嗎**（`shape_named()`）
            # —— 講法是後來才有的，在那之前寫的十一份文案用的正是「時間線」
            # 的角色。認得出來就印，不回頭改檔案。
            "shape": rules_module.shape_named(script),
            # 原稿還是人改的，以及從哪一份改出來的。**清單上看得見才有意義**
            # —— 「模型交的那一份不准被覆蓋」保護的如果是一個沒有人認得出來
            # 的檔案，那條規則就只是讓文案清單變長。
            "by_hand": by_hand(script),
            "from_script": str((script.get("answered") or {})
                               .get("from_script") or ""),
            "house": sums.get("house", ""),
            "seconds": sums["seconds"],
            "characters": sums["characters"],
            "over": sums["over"],
            "unsourced": len(sums["unsourced"]),
            "lines": len(sums["lines"]),
            "sources": sum(len(script.get("sources", {}).get(kind) or [])
                           for kind in ("video", "reports", "images")),
            # 比對換算過的名字：`filed` 裝的是題目名稱，而文案存的是主鍵。
            # 直接比會永遠是 False —— 收起來的題目，它的文案還會留在清單上。
            "folded": who in filed,
            # Pinned is the script's own -- the one being worked on this hour
            # is not the same question as which topic matters this week.
            "pinned": bool(script.get("pinned")),
            # 壓過片沒有。算出來的（檔案在不在），不是存的第二份旗子 ——
            # 這個專案已經為「存一份會分家的事實」修過幾次，最近的一次是
            # `pile["scripts"]` 空了好幾個星期而十份文案就在磁碟上。
            #
            # 為什麼清單上要有：開一份文案之前，「這份壓過了嗎」決定要不要
            # 開它。以前只有點進去才看得到（右邊那塊要等 /api/script/film
            # 回來），於是十七份文案要點十七次才知道哪一份還沒壓。
            "film": film_time(name),
            # 挑過畫面了沒有。算出來的（看每一句有沒有 show／pic／clip），
            # 不是存的旗子 —— 停在 mend 的那一份要在清單上就認得出來，
            # 不然「還沒挑畫面」和「挑了但很爛」長得一樣。
            "shots": has_shots(script),
            "modified": int(path_for(name).stat().st_mtime),
        })
    return found
# 一種卡要填什麼，以及**多給哪一格就換一批畫法**。
#
# 寫在這裡而不是壓片的時候才發現：一個 `bars` 的 row 值寫著「超過 1/3」通過
# 了八道門，然後在四分鐘後的 ImageDraw 裡死掉（`could not convert string to
# float`）。這個專案其他的畫面錯誤都是安靜地失敗，只有這一種吵鬧而且很晚 ——
# 那是另一種昂貴。
#
# **這張表是卡片規格唯一的一份。** 四個地方讀它：`card_wrong()`（門）、
# `/api/script/card-kinds`（網頁上那張表單）、`rules._card_table()`（送給
# 模型的字彙表）、以及卡片編輯器要不要警告「換種類會丟掉字」。手寫第二份就是
# 那幾邊會分岔的開始 —— 而那已經發生過：`word` 和 `swap` 的畫法都會畫
# `under`，兩張表都沒列，於是九張卡從來沒有底下那行字。
#
# ## 為什麼有 `ways`
#
# 2026-09-17 之前是 16 種卡，而模型只用過 6 種。`bars`、`chain`、`queue`、
# `stack`、`clock` 一次都沒被選過 —— 材料明明有（95%、一成報酬那幾個比例
# 全被寫成 `number`，清單全寫在 `outro` 的 points 裡）。
#
# 原因是那 16 種混了三種軸：**畫成什麼形狀**（條、圈、人）、**放幾個東西**
# （兩個、多個）、**在說什麼話**（取代、挑出、收束）。模型要寫的是話，不是
# 形狀 —— 所以說話那一軸它選得動，形狀那一軸它選不動。
#
# 現在只有一條軸：**種類＝這句話的形狀**。畫成什麼由「你還多給了什麼」決定。
#
#     模型選         哪一種卡 ＋ 多給哪一格      死的，寫在這張表
#     程式選         那一批裡的哪一支            散的，雜湊（`cards.way_for()`）
#
# 「畫成沙漏還是格子」跟論證無關，模型不該參與。
#
# ## 每一格怎麼讀
#
#     need     不填畫不出來。`(形狀, 中文名)`，形狀給門判（list／number／any）
#     extra    可以留空
#     ways     多給哪一格就換一批畫法。`when` 是那一格的名字，`None` 是預設
#              （**必須剛好一個，而且排最後**）。`need`／`extra` 是這一批
#              額外要的欄位
#
# 一張卡只准落在一個分支：同時寫了 `part` 和 `rows`，代表模型自己也沒決定
# 這張卡在說什麼，而那正是要它決定的事（`card_wrong()` 會擋）。
CARD_SHAPE: dict[str, dict[str, Any]] = {
    "word":   {"name": "一句斷言",
               "need": {"title": ("any", "那句話")},
               "extra": {"under": "底下那行小字",
                         "colour": "主色（色碼，留空吃色調）"},
               "ways": [{"key": "掀開", "when": "ask",
                         "name": "先問一個問題，答案蓋著，再掀開",
                         "need": {"ask": ("any", "先出現的那個問題")}},
                        {"key": "說出來", "when": None,
                         "name": "直接講"}]},
    "ring":   {"name": "一個詞，值得被指出來",
               "need": {"value": ("any", "被圈起來的詞")},
               "extra": {"title": "前導（「這就是所謂的」）",
                         "under": "底下那行小字",
                         "colour": "主色（色碼，留空吃色調）"}},
    # 量只有一個入口。本來 `number`／`bars`／`clock`／`queue` 四種並列，而
    # 後三種一次都沒被選過 —— 比例被寫成 number、清單被寫進 outro。
    #
    # `value` 不是共同必填：`rows` 那一批畫的是好幾個量、`count` 那一批畫的
    # 是幾個人，兩批都沒有「一個主值」可畫。所以必填掛在分支上。
    # `under` 和 `colour` 掛在批上不是掛在種類上 —— 「比大小」那一批畫的是
    # 好幾根條子，沒有主色可套，也沒有一行小字的位置。掛在種類上的話表單和
    # prompt 都會說它有，而畫出來沒有，那是這個專案最貴的那種失敗（沒有
    # 例外、每一道門都過，只是畫面上少了東西）。`studio/_cardfields.py`
    # 一批一批畫出來對，不是憑記憶列的。
    "number": {"name": "一個量",
               "need": {},
               "extra": {"title": "標題"},
               "ways": [{"key": "佔多少", "when": "part",
                         "name": "它佔整體的多少（圈／軸／沙漏／格子）",
                         # 中間的字由程式照 part 印成百分比（`cards.part_text()`），
                         # 不再要 value —— 圈和數字是同一件事，記一份（2026-10-03）。
                         "need": {"part": ("number", "佔整體的幾成（0–1）；"
                                           "畫面中間印成百分比")},
                         "extra": {"under": "底下那行小字",
                                   "colour": "主色（色碼，留空吃色調）"}},
                        {"key": "比大小", "when": "rows",
                         "name": "幾個量比大小（條／柱／點／分段／天平）",
                         "need": {"rows": ("list", "每一列：名稱、數值")}},
                        {"key": "幾個人", "when": "count",
                         "name": "數量畫成人（一排／方陣／一落／格子／一群）"
                                 "；畫不下就畫到滿，數字印在旁邊",
                         "need": {"count": ("number", "有多少，多大都可以")},
                         "extra": {"value": "那個數字要怎麼寫（「6.5 萬」比"
                                            "「65,000」好讀）。不寫就印 count 本身",
                                   "under": "底下那行小字",
                                   "colour": "主色（色碼，留空吃色調）"}},
                        {"key": "就是這個數", "when": None,
                         "name": "一個數字自己站著",
                         "need": {"value": ("any", "**只放那個量本身**，最多六個字"
                                            "（「70」「近 70 架」「1.4 億」）。"
                                            "單位和名詞放 under —— 這一格會被"
                                            "放到很大，字多就自動縮小，"
                                            "縮完就不像一個數字了")},
                         "extra": {"under": "底下那行小字",
                                   "colour": "主色（色碼，留空吃色調）"}}]},
    "split":  {"name": "兩邊，平等",
               "need": {"branches": ("list", "兩支，各自一段字")},
               "extra": {"title": "標題"}},
    # `kept` 是「舊的還算不算數」。本來 `swap` 和 `compare` 是兩種卡，而兩種
    # 都吃 was/now —— 模型寫過「用電變多電費漲 → 反而可能跌」，那不是取代是
    # 對照，而它選了 swap。它已經在混用了。
    "swap":   {"name": "前後",
               "need": {"was": ("any", "原本是什麼"),
                        "now": ("any", "後來變成什麼")},
               "extra": {"title": "標題", "under": "底下那行小字",
                         "colour": "主色（色碼，留空吃色調）"},
               "ways": [{"key": "都留著", "when": "kept",
                         "name": "兩邊都還成立，並排看差別",
                         "need": {"kept": ("any", "寫 true")},
                         "extra": {"change": "中間加進去的那個變化"}},
                        {"key": "換掉", "when": None,
                         "name": "舊的不算數了，被劃掉／滑走／撕開"}]},
    # 一串。`how` 說這串是什麼關係 —— 本來那是五種卡（stack／chain／pick／
    # fold／expand），而它們的資料形狀一模一樣。同一份 items 抽到 `_stack`
    # 收在三條、抽到 `_pick` 收在一條，**標題說三個、畫面剩一個，而決定的是
    # 雜湊不是模型**。
    "list":   {"name": "一串",
               "need": {"items": ("list", "一串，一項一段字"),
                        "how": ("any", "這串是什麼關係")},
               "extra": {"title": "標題"},
               "ways": [{"key": "先後", "when": None, "how": "先後",
                         "name": "先這個，然後那個",
                         "extra": {"under": "底下那行小字"}},
                        {"key": "挑一件", "when": None, "how": "挑一件",
                         "name": "其他不是重點，是這件",
                         "need": {"focus": ("any", "要留下的那一件"
                                                   "（必須是 items 裡的一項）")}},
                        {"key": "收成一句", "when": None, "how": "收成一句",
                         "name": "它們加起來就是這句",
                         "need": {"focus": ("any", "收出來的那一句"
                                                   "（不在 items 裡）")},
                         "extra": {"colour": "主色（色碼，留空吃色調）"}},
                        {"key": "長出面向", "when": None, "how": "長出面向",
                         "name": "一個核心長出這幾個",
                         "need": {"focus": ("any", "中間那個核心")},
                         "extra": {"colour": "主色（色碼，留空吃色調）"}},
                        {"key": "並列", "when": None, "how": "並列",
                         "name": "這幾件事都成立",
                         "extra": {"under": "底下那行小字",
                                   "colour": "主色（色碼，留空吃色調）"}}]},
    "outro":  {"name": "結尾頁（只能用在最後一句）",
               "need": {"points": ("list", "三到四個步驟"),
                        "title": ("any", "那句活下來的話")},
               "extra": {"under": "底下那行小字",
                         "colour": "主色（色碼，留空吃色調）"}},
}

# 每一種卡都可以有的。`bg`／`bg_stock` 不在裡面：底是用「換底」那個抽屜挑的，
# 在表單裡再放一格路徑，就是同一件事兩個入口。
#
# `ghost` 本來掛在 `number` 的 `extra` 底下 —— 它是共通的（`_ground()` 畫的，
# 每一種卡都吃），掛在一種卡旁邊的結果是：表單上只有 number 給得出來，
# prompt 也只在 number 那一行列，於是其他十四種卡從來沒有人寫過。
# **一個欄位放在哪裡，就決定了誰會用它。**
#
# `colour` 沒有放進來：`bars` 的顏色在每一列自己的第三格，`split` 的兩端本來
# 就是兩個顏色 —— 那幾批吃不下一個「主色」。所以它列在真的會畫它的那幾種的
# `extra` 裡，而 `studio/_cardfields.py` 會畫出來對，不是憑記憶列的。
CARD_COMMON = {"note": "出處（畫在畫面頂端）", "tone": "色調",
               "ghost": "背後放大的一兩個字"}


def ways_of(kind: str) -> list[dict[str, Any]]:
    """這一種卡有哪幾批畫法。沒有分支的回一批空的。"""
    one = CARD_SHAPE.get(kind) or {}
    return list(one.get("ways") or [{"key": "", "when": None}])


def way_of(spec: dict[str, Any]) -> dict[str, Any]:
    """這一張規格落在哪一批。**先到先得，`when` 是 None 的排最後。**

    `list` 那一種是照 `how` 分的，不是照「有沒有給」—— 一串東西的關係是一句
    話，不是一個欄位在不在。其餘幾種是照有沒有給（多給 `part` 就畫成圈）。
    """
    kind = str(spec.get("kind") or "word")
    batches = ways_of(kind)
    for one in batches:
        if one.get("how") is not None:
            if str(spec.get("how") or "").strip() == one["how"]:
                return one
        elif one.get("when") and _has_field(spec, one["when"]):
            return one
    for one in batches:                       # 預設那一批
        if one.get("when") is None and one.get("how") is None:
            return one
    return batches[-1]


def _has_field(spec: dict[str, Any], field: str) -> bool:
    """這一格有沒有真的給值。

    **0 和 0.0 算有給** —— `part: 0` 是「一點都沒有」，那是一句話，不是沒寫。
    空字串、空清單算沒給：那是模型留了欄位卻沒填，跟沒寫是同一件事。
    """
    value = spec.get(field)
    if value is None:
        return False
    if isinstance(value, str):
        return bool(value.strip())
    if isinstance(value, (list, dict)):
        return bool(value)
    return True


def needs_of(spec: dict[str, Any]) -> dict[str, Any]:
    """這一張規格要填哪些欄位：種類共同的，加上它落在那一批要的。"""
    kind = str(spec.get("kind") or "word")
    one = CARD_SHAPE.get(kind)
    if one is None:
        return {}
    out = {field: shape for field, (shape, _label) in one["need"].items()}
    batch = way_of(spec)
    for field, (shape, _label) in (batch.get("need") or {}).items():
        out[field] = shape
    return out


# 門讀的那一份，從上面那張表算出來 —— 不是另外寫一份。
# 只有「這一種卡共同的必填」；分支自己的必填要問 `needs_of(spec)`。
CARD_NEEDS: dict[str, dict[str, Any]] = {
    kind: {field: shape for field, (shape, _label) in one["need"].items()}
    for kind, one in CARD_SHAPE.items()
}



def _is_number(value: Any) -> bool:
    try:
        float(value)
    except (TypeError, ValueError):
        return False
    return True


def unrooted(script: dict[str, Any]) -> list[dict[str, Any]]:
    """報導延伸片型：引用的事實裡，有幾則真的來自原文那一篇。

    這個片型的結論是**預先定好的**（原文的主張），所以它有一個特有的失敗
    方式：素材收回來一大堆，文案卻一則都沒引到原文，於是片子跟那篇報導只剩
    標題有關係。其他片型不會這樣，因為它們沒有「原文」。

    只在片型宣告了 `seed.least_facts` 的時候生效 —— argue 和 story 沒有那一欄，
    這道門對它們回空清單，不是回「過了」。

    **2026-09-08 之前這道門做不出來**：那時文案的 `from` 存的是媒體名，事實
    也沒有 `source`，程式無從得知一句話是不是引自原文。現在兩邊都是主鍵，
    這件事變成兩次查表。
    """
    least = int(rules_module.of(script, "seed.least_facts", 0) or 0)
    if least <= 0:
        return []
    from core import topic as topic_module
    name = str(script.get("topic") or "")
    try:
        pile = topic_module.load(name)
    except (ValueError, FileNotFoundError):
        # 題目讀不到就不擋。這道門的證據不在文案裡，而**拿不到證據不等於
        # 違規** —— 擋下來的話，任何一個題目被改名都會讓舊文案過不了門。
        return []
    roots = {str(one.get("pk")) for one in pile["sources"]["reports"]
             if one.get("seed") and one.get("pk")}
    if not roots:
        # **沒有原文的時候，只有「非有不可」的片型才擋。**
        #
        # extend 的定義就是「以一篇報導為中心」，沒有原文那個片型不成立。
        # unfold 和 story 的原文是選配的 —— 梅西納那題（34 篇報導、沒有
        # 任何一篇是貼進來的原文）就是那樣寫出來的。
        #
        # 2026-09-19 把 `seed.least_facts` 加給那兩個片型的時候漏了這一格，
        # 於是那題的四份文案全部被擋，而理由是一句不成立的話。
        # **加一道門給 A，而擋到了從來沒有 A 的 B。**
        if rules_module.of(script, "seed.required", False):
            return [{"why": "這個片型要從一篇原文出發，"
                            "但題目裡沒有標 seed 的報導"}]
        return []
    facts = {str(one.get("pk")): one for one in topic_module.facts_of(pile)}
    quoted = [line.get("from") for line in (script.get("lines") or [])
              if line.get("from")]
    from_root = [one for one in quoted
                 if str((facts.get(str(one)) or {}).get("source") or "") in roots]
    if len(from_root) >= least:
        return []
    return [{"why": f"只有 {len(from_root)} 句引到原文的事實，要 {least} 句"
                    f"（引用的 {len(quoted)} 句裡）",
             "roots": sorted(roots), "from_root": from_root}]


def _branch_wrong(kind: str, spec: dict[str, Any]) -> list[str]:
    """這一張規格落在哪一批，本身有沒有問題。

    三種問題，都是**畫得出來但意思不對**的那一類 —— 沒有例外、沒有測試失敗，
    只是卡片說的話跟文案想說的不一樣：

        同時落在兩批     `number` 寫了 `part` 又寫了 `rows`。程式會選一邊，
                       而那代表模型自己也沒決定這張卡在說什麼
        `how` 不認得    `list` 的 `how` 寫了五種以外的字。程式退回「並列」，
                       於是一串有先後的事被畫成並列的清單
        `focus` 站錯邊   「挑一件」要挑清單裡的一項，「收成一句」要收出清單
                       外的一句。寫反了兩邊都畫得出來
    """
    out: list[str] = []
    batches = ways_of(kind)
    hows = [one["how"] for one in batches if one.get("how") is not None]
    if hows:
        said = str(spec.get("how") or "").strip()
        if said and said not in hows:
            out.append(f"{kind} 卡的 how 寫「{said}」，只能是："
                       + "、".join(hows))
    else:
        hit = [one["when"] for one in batches
               if one.get("when") and _has_field(spec, one["when"])]
        if len(hit) > 1:
            out.append(f"{kind} 卡同時寫了 {'、'.join(hit)} —— 一張卡只能說"
                       f"一件事，留一個就好")
    batch = way_of({**spec, "kind": kind})
    if "focus" in (batch.get("need") or {}):
        focus = str(spec.get("focus") or "").strip()
        inside = focus in [str(one).strip() for one in (spec.get("items") or [])]
        if focus and batch.get("how") == "挑一件" and not inside:
            out.append(f"「挑一件」的 focus「{focus}」不在 items 裡 —— "
                       f"要挑出其中一項；收出新的一句用「收成一句」")
        if focus and batch.get("how") in ("收成一句", "長出面向") and inside:
            out.append(f"「{batch['how']}」的 focus「{focus}」是 items 裡的一項"
                       f" —— 那一句要是新的；挑一項出來用「挑一件」")
    return out


def card_wrong(script: dict[str, Any]) -> list[dict[str, Any]]:
    """Cards whose spec the renderer cannot draw.

    `undrawn` asks whether a card is there at all. This asks whether the one
    that is there can be drawn, which is a different question and the one that
    stopped a finished script four minutes into encoding.
    """
    faults = []
    for index, line in enumerate(script.get("lines") or []):
        spec = line.get("card")
        if not spec:
            continue
        kind = str(spec.get("kind") or "word")
        if kind not in CARD_SHAPE:
            faults.append({"line": index, "say": line.get("say", ""),
                           "why": f"沒有這種卡：{kind}"})
            continue
        # **問這一張落在哪一批**，不是問這一種卡共同要什麼 —— `number` 的
        # `value` 只有「就是這個數」和「佔多少」那兩批要，`rows` 那批畫的是
        # 好幾個量，沒有一個主值可畫。
        for why in _branch_wrong(kind, spec):
            faults.append({"line": index, "say": line.get("say", ""),
                           "why": why})
        for field, shape in needs_of(spec).items():
            value = spec.get(field)
            if value in (None, "", [], {}):
                faults.append({"line": index, "say": line.get("say", ""),
                               "why": f"{kind} 卡少了 {field}"})
            elif shape == "list" and not isinstance(value, list):
                faults.append({"line": index, "say": line.get("say", ""),
                               "why": f"{kind} 卡的 {field} 要是清單"})
            elif shape == "number" and not _is_number(value):
                faults.append({"line": index, "say": line.get("say", ""),
                               "why": f"{kind} 卡的 {field} 要是數字，寫的是「{value}」"})
        # A bar's length is its number. A row that says 「超過 1/3」 is a
        # sentence, and the renderer will try to make a width out of it.
        if spec.get("rows"):
            for row in spec.get("rows") or []:
                if not isinstance(row, (list, tuple)) or len(row) < 2:
                    faults.append({"line": index, "say": line.get("say", ""),
                                   "why": "bars 的每一列要是 [名稱, 數字]"})
                elif not _is_number(row[1]):
                    faults.append({"line": index, "say": line.get("say", ""),
                                   "why": f"bars 的長度要是數字，寫的是「{row[1]}」"})
                elif len(row) > 2 and (why := _not_a_colour(row[2])):
                    faults.append({"line": index, "say": line.get("say", ""),
                                   "why": f"bars 的顏色{why}"})
        if (why := _not_a_colour(spec.get("colour"))):
            faults.append({"line": index, "say": line.get("say", ""),
                           "why": f"{kind} 卡的 colour{why}"})
    return faults


# 一張卡自己加的東西（`cards.with_extras()`）。座標是**中心點**。
FRAME_W = rules_module.look("frame.width", 1080)
FRAME_H = rules_module.look("frame.height", 1920)


def extra_fault(one: Any) -> str:
    """這一筆 extras 有什麼問題。沒問題回空字串。

    **門和存檔那一支問同一個。** 兩份會分岔，而分岔的症狀是「網頁存得進去、
    壓片的時候那張圖不見了」—— 而它不見了不會報錯：`cards.with_extras()`
    的規矩是壞的那一筆跳過、別的照畫，一張少一個裝飾的卡比一支壓不出來的
    片好。那個規矩是對的，代價就是**沒有人會知道**，所以要在這裡知道。
    """
    if not isinstance(one, dict):
        return "要是一組欄位"
    kind = str(one.get("kind") or "")
    if kind not in ("text", "photo"):
        return f"沒有這種元件：{kind or '（空的）'}"
    for key, most in (("x", FRAME_W), ("y", FRAME_H)):
        if not _is_number(one.get(key)):
            return f"{key} 要是數字，寫的是「{one.get(key)}」"
        # 中心點跑出畫面 = 那個東西在成片上看不到，而畫面上不會有任何徵兆。
        if not 0 <= float(one[key]) <= most:
            return f"{key} 跑出畫面了：{one[key]}（要在 0 到 {most} 之間）"
    if kind == "text":
        if not str(one.get("say") or "").strip():
            return "文字是空的"
        if not _is_number(one.get("size")) or not 12 <= float(one["size"]) <= 300:
            return f"字級要在 12 到 300 之間，寫的是「{one.get('size')}」"
        if (why := _not_a_colour(one.get("colour"))):
            return f"顏色{why}"
        return ""
    where = str(one.get("file") or "")
    if not where:
        return "沒說是哪一個檔案"
    # **只收 repo 底下的檔案**。路徑是從網頁存進文案的，接到什麼就開什麼
    # 等於讓那一格決定伺服器讀哪個檔。`cards._extra_photo()` 也擋一次。
    spot = (ROOT / where).resolve()
    if not str(spot).startswith(str(ROOT.resolve())):
        return f"不在這個專案裡：{where}"
    if not spot.is_file():
        return f"檔案不在了：{where}"
    # 存在不等於打得開。問 Pillow 而不是看副檔名 —— 最後要開它的是 Pillow，
    # 而它只讀檔頭，代價幾乎是零（`_not_a_colour()` 同一個理由）。
    from PIL import Image, UnidentifiedImageError
    try:
        with Image.open(spot):
            pass
    except (OSError, UnidentifiedImageError):
        return f"這個檔案不是圖：{where}"
    if not _is_number(one.get("w")) or not 8 <= float(one["w"]) <= FRAME_W:
        return f"寬度要在 8 到 {FRAME_W} 之間，寫的是「{one.get('w')}」"
    return ""


def _cover_pic_file(script: dict[str, Any], pic: str) -> str:
    """封面寫的照片（主鍵或路徑）→ 檔案路徑。查不到（沒有題目、主鍵不在）回空字串。"""
    if pic.startswith("P"):
        topic = str(script.get("topic") or "")
        return file_of(topic, pic) if topic else ""
    return pic


def cover_bad(script: dict[str, Any]) -> list[dict[str, Any]]:
    """縮圖上會出事的地方。**一份文案只有這一格是別人點進來之前看得到的。**

    片子裡的每一道門擋的都是「點進來之後」的事。縮圖沒有人守 —— 標語縮到
    讀不到、沒挑照片（退回一張跟這題無關的預設圖）、挑到別家電視台的截圖，
    三種都畫得出來、每一道門都過，只是這支片沒有人點。

    判準全部問畫法那一邊（`cards.cover_*`），不在這裡自己算一套 —— 兩個
    地方算同一件事，就會有一個是假的。字級、字數照這份文案的語言（`cards.cover_language()`）。
    """
    from core import cards as cards_module
    from core import language as language_module
    with cards_module.cover_language(language_module.of_script(script)):
        return _cover_bad(script)


def _cover_bad(script: dict[str, Any]) -> list[dict[str, Any]]:
    from core import cards as cards_module
    cover = script.get("cover")
    out: list[dict[str, Any]] = []
    if not isinstance(cover, dict) or not str(cover.get("tagline") or "").strip():
        return [{"why": "沒有封面", "say": ""}]
    tagline = str(cover["tagline"]).strip()
    plain, hot = cards_module.cover_marked(tagline)
    if tagline.count(cards_module.HOT) % 2:
        out.append({"why": "星號沒有成雙", "say": tagline})
    elif hot and all(hot):
        out.append({"why": "整句都被星號包起來，沒有強調可言", "say": tagline})
    if not cards_module.cover_fits(tagline):
        # **報真的畫出來那個字級**，不是折行那一步的。字級折完還會再縮一次
        # （整疊要塞進人偶頭頂以上），報前者等於報一個畫面上不存在的數字。
        put = cards_module.cover_layout(tagline, str(cover.get("under") or "x" * 10))
        size = put["size"]
        out.append({"why": f"主標 {len(plain)} 個字，排成 {len(put['rows'])} 行，"
                           f"畫出來只有 {size} 級"
                           f"（下限 {cards_module.cover_conf().get('tagline_least', 168)}），"
                           f"縮圖上讀不到", "say": tagline})
    # **結尾的問號驚嘆號留著。** 它們帶意思（「誰在剪海底電纜？」），而且在
    # 句尾不會被推到行中間懸著。要擋的是句子中間的逗號句號 —— 那個字級下它
    # 只是一個佔位置的洞，而且折行會把它甩到上一行的尾巴。
    if stops := [one for one in plain.rstrip("？！?!")
                 if one in cards_module.NO_LEAD]:
        out.append({"why": f"主標中間有標點（{''.join(stops)}）—— 那個字級下"
                           f"它只是一個佔位置的洞，而且折行會把它甩到上一行"
                           f"的尾巴。結尾的問號驚嘆號不算", "say": tagline})
    if not str(cover.get("pic") or "").strip():
        out.append({"why": "沒挑照片 —— 會退回一張跟這個題目無關的預設圖",
                    "say": tagline})
    elif (where := _cover_pic_file(script, str(cover["pic"]))) and cards_module.cover_too_small(where):
        out.append({"why": f"封面照片太小，要放大 {cards_module.cover_upscale(where):.1f} 倍才撐得滿"
                           f"（最多 {cards_module.cover_conf().get('most_upscale', 2.5)} 倍）"
                           f"—— 素材清單上標著「太小，不能當封面」的不要排",
                    "say": tagline})
    under = str(cover.get("under") or "").strip()
    if not under:
        out.append({"why": "沒有副標 —— 主標製造懸念，沒人交代這是哪一件事",
                    "say": tagline})
    elif cards_module.cover_under_size(under) < int(
            cards_module.cover_conf().get("under_least", 68)):
        out.append({"why": f"副標 {len(under)} 個字，縮到讀不到", "say": under})
    return out


def extras_lost(script: dict[str, Any]) -> list[dict[str, Any]]:
    """卡片上自己加的東西，有哪幾筆到壓片那天會安靜地消失。

    `cards.with_extras()` 遇到壞的一筆會跳過那一筆、把卡照畫完 —— 那是刻意
    的，一張少一個裝飾的卡比一支壓不出來的片好。但那也表示：換了一張照片、
    重收一次素材、檔案被搬走，那張圖就從卡上不見了，**而程式跑得完完全全
    成功**。這正是這個專案最貴的那一類錯。

    所以跳過歸跳過，這裡在壓片前先數一次。
    """
    faults = []
    for index, line in enumerate(script.get("lines") or []):
        spec = line.get("card")
        if not isinstance(spec, dict):
            continue
        rows = spec.get("extras")
        if rows in (None, [], ""):
            continue
        if not isinstance(rows, list):
            faults.append({"line": index, "say": line.get("say", ""),
                           "why": "extras 要是清單"})
            continue
        for order, one in enumerate(rows, 1):
            if (why := extra_fault(one)):
                faults.append({"line": index, "say": line.get("say", ""),
                               "why": f"第 {order} 個元件：{why}"})
    return faults


def _not_a_colour(value: Any) -> str:
    """這個值 Pillow 畫不畫得出來。空的不算錯 —— 沒填就用該段 tone 的顏色。

    這一項是這道門的第二次補課，而兩次都是同一種卡、同一個地方炸的。第一次
    是 `bars` 的長度寫成「超過 1/3」；這一次是顏色寫成 `ok` 和 `warn`，
    十四道門全過，四分鐘後死在 ImageDraw 的
    `ValueError: unknown color specifier: 'ok'`。

    問 Pillow 而不是自己列一張合法名單：最後要畫的是它，而它認得的東西
    （`#ff7a4d`、`red`、`rgb(20,30,40)`）比任何一張手寫的表都多。一張自己維護
    的名單會漏掉合法的值，而那種誤報最後會讓人把門關掉。

    `visual.md` 也補了一行說顏色要寫什麼 —— 門擋得住，但擋下來的代價是整份
    退回重寫，而那一行的成本是零。
    """
    if value in (None, ""):
        return ""
    if not isinstance(value, str):
        return f"要是顏色字串，寫的是「{value}」"
    from PIL import ImageColor
    try:
        ImageColor.getrgb(value)
    except ValueError:
        return f"「{value}」不是顏色，要寫 #ff7a4d 這種，或者留空用該段的色調"
    return ""
