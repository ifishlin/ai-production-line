# 平台的規則：我們過得了嗎

YouTube 的營利政策裡，這個專案唯一真正會踩到的是 **Inauthentic Content**
（2025-07-15 從 "Repetitious content" 改名）。這份文件把政策原文跟我們**實際
產出的東西**逐條對一次，並且說清楚哪幾條是猜的。

政策抓的日期：**2026-09-21**，來源
[YouTube 頻道營利政策](https://support.google.com/youtube/answer/1311392)。
**政策文字會改，執行上的判準沒有公開** —— 這份文件會過期，改版之前先重抓一次。

---

## 政策說了什麼

兩條要求：

> **"Be your original creation."** 借用別人的東西要
> **"change it significantly to make it your own."**
>
> **"Not be mass-produced, generic, repetitive, or manipulative."**
> 要 "made for the enjoyment or education of viewers, rather than for the
> sole purpose of getting views."

違規的例子裡跟我們相關的三條：

```
1  "content that looks like it's made with a template with little to no
    variation across videos, or content that's easily replicable at scale"

2  "AI-generated content made with generic or unoriginal templates giving the
    impression of mass production **without adding the creator's original,
    authentic insights or perspective**"

3  "Image slideshows, templated storylines, or scrolling text with minimal or
    no narrative, commentary, or educational value"
```

明確允許的：

> "using creative tools to assist in delivering a **unique, well-researched,
> or creative narrative**, like **using AI to edit your video scripts** or
> generate a unique background visual"

判定是**頻道層級**的："applies to your channel as a whole; if you have many
videos that violate the guidelines, monetization may be removed from your
entire channel."

---

## 最重要的一句話

第 2 條和第 3 條都有一個轉折詞：

```
2  …giving the impression of mass production
   **without adding the creator's original, authentic insights or perspective**

3  …templated storylines, or scrolling text
   **with minimal or no narrative, commentary, or educational value**
```

**模板不是罪，模板加上沒有觀點才是。** 用 AI 寫稿被明確列在允許那一欄，
機器配音也沒有被點名禁止。所以這個專案要守的不是「不要像模板」，是
**「每一支片都看得出有人的判斷在裡面」**。

---

## 逐條對我們

| 政策講的 | 我們的實況 | |
|---|---|---|
| 版面模板無變化 | 每支片版面相同：字幕位置、gist、原文底版、結尾卡、訂閱標記 | ✅ 見下面〈版面一致不是問題〉 |
| 劇情模板 | 磁碟上 7 份文案**全部是 `unfold`**（勾子→升溫→反差→收梗），而且 `structure` 那道門**檢查順序**、強制執行它 | ⚠️ **這是主軸**，見 `BIG.md` 十八 |
| 可規模化複製 | 整個 repo 就是為了這件事蓋的（`tools/run_pipeline.py`） | ⚠️ 中 |
| 借用要大幅改造 | 借來的佔 50–65%（`borrowed.least`／`most`），但**切在特定引句上**（`passages.from_facts()`）、疊我們自己的字幕、嵌進論證、出處燒在畫面上 | ✅ 站得住 |
| 有沒有原創觀點 | 每份文案有一個 `view`（主張），事實從多家報導交叉挑、每句標 `from` | ✅ 護身符 |
| 有沒有 narrative／commentary | 台詞是原創寫作，不是把報導唸出來 | ✅ |
| AI 寫稿 | 明確允許 | ✅ |
| 機器配音 | 沒有被點名。但它是最容易一眼認出來的信號，會加強「量產」的印象 | ⚠️ 弱 |

---

## 版面一致不是問題

**這一條我第一版判錯了，使用者 2026-09-21 指出來的：「新聞頻道當然是這樣啊」。**

政策的用詞是 "**generic or unoriginal** templates" —— 修飾詞在那裡：

```
generic／unoriginal   隨手可得、誰都能套的版型；換個題目就是另一支一樣的片
自己蓋的              我們的外框、卡片系統、出處規則都是從零做的
```

**重複不是問題，「誰都能做出同一支」才是問題。** TLDR News 每天一支、同一個
版面、同一個聲音、同一個結構，照樣營利；BBC、Vox 也都是 —— 固定版面正是
新聞頻道建立辨識度的方式。

判準是一句話：**把版面拿掉，還剩下什麼？** 新聞頻道剩下報導；量產頻道什麼
都不剩，因為版面本身就是產品。

用這個判準看我們：

```
每支片變的    事實（多家交叉挑）、引句和它對應的影片段落、台詞、
              卡片種類和畫法、卡片上的字、照片、情境底、主張
每支片不變的  外框、結尾卡、頻道標記、四個角色的順序、節奏規則
```

不變的那一排全部是**品牌和節奏**，變的那一排全部是**內容**。這是新聞頻道的
形狀，不是量產的形狀。

**所以不要為了「看起來不一樣」去把版面打散** —— 那會同時毀掉辨識度，而且
換不到任何合規空間。

**真正的軸是故事結構**，完整分析見
[`youtube_shorts_template_risk_and_solution.md`](../reference/notes/youtube_shorts_template_risk_and_solution.md)
和 `docs/BIG.md` 第十八項。兩句話：

```
可以固定   Brand System —— 版面、字幕樣式、卡片、轉場、語氣、Intro／Outro
不可固定   Story Structure —— 第幾段講什麼、資訊順序、元件出場順序
```

判準是**影片之間可不可以互換**：把人名、數字、照片、新聞片段換掉，其他
結構幾乎全一樣，就是模板工廠。

而且**換題材沒有用** —— 即使每天題材都不同，骨架一樣就還是模板；反過來，
二十支都是突發事件新聞，只要每支找到不同的故事核心，就是二十個不同的敘事。
要的是 Story Angle 的變化，不是題材的變化。

---

## 判斷

**單支片看，過得了。** 第 2、3 條的轉折詞救得了我們：有研究、有觀點、有出處、
有原創的台詞。

**頻道層級看，剩下的風險比第一版估的小。** 扣掉版面那一條（見上一節）之後，
真正還站著的只有一件事：**每一支片有沒有人的判斷在裡面**。而這件事我們是有的
—— 文案要人看過才壓、字幕可以改、卡片可以換、情境影片會被退掉，整個
`studio/` 存在的理由就是這個。

值得留意的只有兩項，而且都是**程度**問題不是**性質**問題：

```
片型單一   7 份全是 unfold。四種片型裡只用一種，等於自願放棄一個變化維度
量         產出速度如果遠快於「有人真的看過每一支」，那個判斷就是假的
```

---

## 該做什麼，照代價排

```
1  片型單一    七份全是 unfold，而系統裡有四種（argue／story／extend）
              題目本來就不同類：一樁竊案跟一份財報不該用同一條起承轉合
              **最便宜**：另外三種早就做好了，只是沒被用

2  維持人的判斷 文案要人看過才壓、字幕改過、卡片換過、情境影片退過。
              這是護身符，而它會被「加快產出」磨掉 ——
              產出速度不該超過「有人真的看完每一支」

3  配音        政策沒有直接禁，AI 寫稿還被明確允許。
              **最後再考慮**，它換到的合規空間最小

不要做       為了「看起來不一樣」把版面打散 —— 見〈版面一致不是問題〉
```

---

## 這份文件的界線

- 我**不能**代替平台判定。上面是拿政策文字對我們的產出，不是保證。
- 執行上的判準沒有公開，而「像不像模板」是人在看。
- 政策文字改過一次（2025-07 改名並擴大範圍），還會再改。
  **動任何一項之前先重抓政策原文**，不要照這份文件的引文做決定。
