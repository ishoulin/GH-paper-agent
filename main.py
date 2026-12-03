import os
import time
import requests
import smtplib
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart
import xml.etree.ElementTree as ET
import google.generativeai as genai

# 1. 讀取環境變數
GEMINI_KEY = os.getenv("GEMINI_API_KEY", "").strip()
SENDER_EMAIL = os.getenv("SENDER_EMAIL", "").strip()
SENDER_PASSWORD = os.getenv("SENDER_PASSWORD", "").strip()
RECEIVER_EMAIL = os.getenv("RECEIVER_EMAIL", "").strip()

# Google 雲端文件相關環境變數
GOOGLE_DOC_ID = os.getenv("GOOGLE_DOC_ID", "").strip()
GOOGLE_CREDENTIALS_JSON = os.getenv("GOOGLE_CREDENTIALS_JSON", "").strip()

if GEMINI_KEY:
    genai.configure(api_key=GEMINI_KEY)

def fetch_pubmed_papers():
    # 完整涵蓋兒科/青少年、生長激素治療(含每週長效劑型)、GnRH agonist(含3M/6M長效劑型)與芳香環轉化酶抑制劑
    query = (
        '('
        '("J Clin Endocrinol Metab"[Journal] OR "Horm Res Paediatr"[Journal] OR '
        '"Eur J Endocrinol"[Journal] OR "Growth Horm IGF Res"[Journal] OR '
        '"Pediatrics"[Journal] OR "JAMA Pediatr"[Journal] OR "Lancet Child Adolesc Health"[Journal]) '
        'OR '
        '("Growth Hormone"[Title/Abstract] OR "Growth Hormone Treatment"[Title/Abstract] OR '
        '"Growth Hormone Therapy"[Title/Abstract] OR "Growth Hormone Deficiency"[Title/Abstract] OR '
        '"rhGH"[Title/Abstract] OR "Somatropin"[Title/Abstract] OR '
        '"Saizen"[Title/Abstract] OR "Norditropin"[Title/Abstract] OR "Genotropin"[Title/Abstract] OR '
        '"Omnitrope"[Title/Abstract] OR "Humatrope"[Title/Abstract] OR '
        '"Somatrogon"[Title/Abstract] OR "Ngenla"[Title/Abstract] OR '
        '"Somapacitan"[Title/Abstract] OR "Sogroya"[Title/Abstract] OR '
        '"Lonapegsomatropin"[Title/Abstract] OR "Skytrofa"[Title/Abstract] OR '
        '"Gonadotropin-Releasing Hormone Agonist"[Title/Abstract] OR "GnRH Agonist"[Title/Abstract] OR "GnRHa"[Title/Abstract] OR '
        '"Leuprolide"[Title/Abstract] OR "Leuprorelin"[Title/Abstract] OR "Leuplin"[Title/Abstract] OR '
        '"Triptorelin"[Title/Abstract] OR "Decapeptyl"[Title/Abstract] OR "Diphereline"[Title/Abstract] OR '
        '"Eligard"[Title/Abstract] OR "Precocious Puberty"[Title/Abstract] OR '
        '"Aromatase Inhibitor"[Title/Abstract] OR "Aromatase Inhibitors"[Title/Abstract] OR '
        '"Letrozole"[Title/Abstract] OR "Anastrozole"[Title/Abstract] OR "Exemestane"[Title/Abstract] OR '
        '"Short Stature"[Title/Abstract] OR "Bone Age"[Title/Abstract])'
        ') AND "last 2 days"[dp]'
    )
    url = f"https://eutils.ncbi.nlm.nih.gov/entrez/eutils/esearch.fcgi?db=pubmed&term={query}&retmode=json&retmax=20"
    
    try:
        res = requests.get(url, timeout=20).json()
        id_list = res.get("esearchresult", {}).get("idlist", [])
        
        if not id_list:
            return []

        ids_str = ",".join(id_list)
        summary_url = f"https://eutils.ncbi.nlm.nih.gov/entrez/eutils/efetch.fcgi?db=pubmed&id={ids_str}&retmode=xml"
        xml_res = requests.get(summary_url, timeout=20)
        
        root = ET.fromstring(xml_res.content)
        papers = []
        
        for article in root.findall(".//PubmedArticle"):
            pmid_elem = article.find(".//PMID")
            pmid = pmid_elem.text if pmid_elem is not None else ""
            
            title_elem = article.find(".//ArticleTitle")
            title = "".join(title_elem.itertext()) if title_elem is not None else "無標題"
            
            abstract_elem = article.findall(".//AbstractText")
            abstract = " ".join(["".join(a.itertext()) for a in abstract_elem]) if abstract_elem else "無摘要內容"
            
            papers.append({
                "pmid": pmid,
                "title": title,
                "abstract": abstract,
                "url": f"https://pubmed.ncbi.nlm.nih.gov/{pmid}/"
            })
        return papers
    except Exception as e:
        print(f"Fetch PubMed error: {e}")
        return []

def is_pediatric_and_endocrine(paper):
    """ 檢查論文是否同時涵蓋「兒科/青少年」與「生長激素 / GnRH agonist / 芳香環轉化酶抑制劑」 """
    text = (paper['title'] + " " + paper['abstract']).lower()
    
    # 1. 【黑名單】先預留空清單，以後有需要排除的詞直接加進引號內即可（注意：空字串 "" 不能放進去，否則會全數排除）
    exclude_keywords = [
        # 例如以後要排除成人乳癌或攝護腺癌可加在這裡：
        # "breast cancer", "prostate cancer",
    ]
    
    if any(ex_kw and ex_kw in text for ex_kw in exclude_keywords):
        return False  
    
    # 2. 兒科/青少年關鍵字集
    pedia_keywords = [
        "pediatric", "pediatrics", "paediatric", "paediatrics",
        "child", "children", "childhood", "infant", "infants",
        "adolescent", "adolescents", "adolescence", "youth",
        "puberty", "pubertal", "prepubertal", "teenager", "teenagers"
    ]
    
    # 3. 生長激素治療、GnRH agonist 與芳香環轉化酶抑制劑關鍵字集
    therapy_keywords = [
        # 生長激素與每日製劑
        "growth hormone", "rhgh", "somatropin", "ghd",
        "saizen", "norditropin", "genotropin", "omnitrope", "humatrope",
        # 每週施打長效生長激素
        "weekly growth hormone", "once-weekly", "long-acting growth hormone", "lagh",
        "somatrogon", "ngenla", "ngenal",
        "somapacitan", "sogroya",
        "lonapegsomatropin", "skytrofa",
        # GnRH agonist 與長效 3M / 6M 劑型
        "gonadotropin-releasing hormone agonist", "gnrh agonist", "gnrha",
        "leuprolide", "leuprorelin", "leuplin", "leuplin 3m",
        "triptorelin", "decapeptyl", "diphereline", "dephereline",
        "eligard", "3-month", "3 month", "6-month", "6 month",
        "precocious puberty",
        # 芳香環轉化酶抑制劑
        "aromatase inhibitor", "aromatase inhibitors",
        "letrozole", "anastrozole", "exemestane",
        # 成長與骨齡核心指標
        "short stature", "bone age", "growth velocity", "height velocity", "final height", "adult height"
    ]
    
    has_pedia = any(kw in text for kw in pedia_keywords)
    has_therapy = any(kw in text for kw in therapy_keywords)
    
    return has_pedia and has_therapy

def summarize_with_gemini(paper):
    prompt = f"""
    你是一位專業的兒科內分泌與兒童成長醫學助理。請閱讀以下論文題目與摘要，輸出繁體中文摘要。
    
    題目: {paper['title']}
    摘要: {paper['abstract']}
    
    請依據以下格式輸出（使用 HTML 標籤）：
    <h3>📌 {paper['title']}</h3>
    <p>🔗 <b>連結</b>: <a href="{paper['url']}">{paper['url']}</a></p>
    <p>💡 <b>3點臨床 Takeaways</b>:</p>
    <ol>
      <li>...</li>
      <li>...</li>
      <li>...</li>
    </ol>
    <hr>
    """
    
    model_name = "gemini-3.6-flash"
    last_error = ""
    
    for attempt in range(2):
        try:
            model = genai.GenerativeModel(model_name)
            response = model.generate_content(prompt, request_options={"timeout": 30})
            if response and response.text:
                return response.text
        except Exception as e:
            last_error = str(e)
            if "429" in last_error or "quota" in last_error.lower():
                print(f"⚠️ 觸發 429 限流，自動冷卻 30 秒後重試 (第 {attempt + 1} 次): {last_error}")
                time.sleep(30)
            else:
                print(f"⚠️ 呼叫 Gemini 發生錯誤 (第 {attempt + 1} 次): {last_error}")
                time.sleep(5)
            continue
            
    print(f"❌ 摘要生成失敗 ({paper['pmid']}): {last_error}")
    return f"<h3>📌 {paper['title']}</h3><p>🔗 <a href='{paper['url']}'>{paper['url']}</a></p><p><i>（AI 摘要生成暫時受限，提供原始連結參考）</i></p><hr>"

def send_email(subject, html_content):
    msg = MIMEMultipart("alternative")
    msg["Subject"] = subject
    msg["From"] = SENDER_EMAIL
    msg["To"] = RECEIVER_EMAIL

    part = MIMEText(html_content, "html")
    msg.attach(part)

    with smtplib.SMTP_SSL("smtp.gmail.com", 465, timeout=20) as server:
        server.login(SENDER_EMAIL, SENDER_PASSWORD)
        server.sendmail(SENDER_EMAIL, RECEIVER_EMAIL, msg.as_string())

def append_to_google_doc(content_text):
    """ 自動將摘要內容插入到指定的 Google Doc 最上方（置頂） """
    if not GOOGLE_DOC_ID or not GOOGLE_CREDENTIALS_JSON:
        print("⚠️ 尚未設定 GOOGLE_DOC_ID 或憑證，略過雲端文件寫入。")
        return

    try:
        import json
        from google.oauth2 import service_account
        from googleapiclient.discovery import build

        creds_dict = json.loads(GOOGLE_CREDENTIALS_JSON)
        creds = service_account.Credentials.from_service_account_info(
            creds_dict, scopes=['https://www.googleapis.com/auth/documents']
        )
        service = build('docs', 'v1', credentials=creds)

        import datetime
        today_str = datetime.datetime.now().strftime("%Y-%m-%d")
        payload_text = f"====================\n 📅 執行日期: {today_str} | 🌱 生長激素與青春期治療\n====================\n" + content_text + "\n\n----------------------------------------\n\n"

        requests_body = [
            {
                'insertText': {
                    'location': {
                        'index': 1,  # 插入在文件最頂端
                    },
                    'text': payload_text
                }
            }
        ]

        service.documents().batchUpdate(
            documentId=GOOGLE_DOC_ID, body={'requests': requests_body}
        ).execute()
        print("✅ 成功將最新摘要內容置頂寫入 Google 雲端文件！")

    except Exception as e:
        print(f"❌ 寫入 Google 雲端文件失敗: {e}")

if __name__ == "__main__":
    print("開始抓取 PubMed 生長激素、GnRHa 與芳香環轉化酶抑制劑論文...")
    papers = fetch_pubmed_papers()
    if not papers:
        print("未抓到符合條件的論文，發送系統每日回報信件...")
        empty_html = """
        <h2>🌱 今日生長激素與青春期成長治療論文推播</h2>
        <p>👋 您好！系統今日已準時為您檢索 PubMed 資料庫。</p>
        <p>🔍 <b>檢索結果</b>：過去 48 小時內，兒科與青少年生長激素治療、GnRH 促效劑及芳香環轉化酶抑制劑領域尚無符合條件的最新重點文獻發表。</p>
        <p>⚡ 系統運作一切正常，明天半夜 03:55 將繼續為您追蹤最新學術動態！</p>
        """
        send_email("🌱 今日生長激素與青春期成長治療論文摘要 - 系統每日回報（本日暫無更新）", empty_html)
        append_to_google_doc("【生長激素與青春期成長治療】本日檢索無符合條件的最新重點文獻發表。")
    else:
        print(f"成功抓到 {len(papers)} 篇論文，開始進行雙重關鍵字篩選與黑名單過濾...")
        
        target_papers = [p for p in papers if is_pediatric_and_endocrine(p)]
        other_papers = [p for p in papers if not is_pediatric_and_endocrine(p)]
        
        # 💡 優先排序：有提到生長激素、GnRH agonist 或芳香環轉化酶抑制劑具體藥物/療法的排最前面
        priority_terms = [
            "growth hormone", "rhgh", "somatropin", "somatrogon", "ngenla", "ngenal",
            "somapacitan", "sogroya", "lonapegsomatropin", "leuprolide", "leuprorelin",
            "leuplin", "triptorelin", "diphereline", "dephereline", "eligard",
            "letrozole", "anastrozole", "exemestane"
        ]
        target_papers.sort(
            key=lambda p: 0 if any(term in (p['title'] + " " + p['abstract']).lower() for term in priority_terms) else 1
        )

        # 🎯 每天湊齊最多 3 篇：合格的優先，不足 3 篇再從其他文章補齊
        TARGET_COUNT = 3
        selected_papers = list(target_papers[:TARGET_COUNT])
        selected_ids = {p["pmid"] for p in selected_papers if p["pmid"]}
        
        if len(selected_papers) < TARGET_COUNT:
            candidates = other_papers + target_papers[TARGET_COUNT:]
            for p in candidates:
                if p["pmid"] and p["pmid"] not in selected_ids:
                    selected_papers.append(p)
                    selected_ids.add(p["pmid"])
                if len(selected_papers) >= TARGET_COUNT:
                    break

        sorted_papers = target_papers + other_papers
                        
        full_html = "<h2>🌱 今日最新生長激素與青春期成長治療重點論文摘要 (PubMed)</h2>"
        
        if not target_papers:
            full_html += """
            <div style="background-color: #fff3cd; padding: 10px; border-left: 4px solid #ffc107; margin: 15px 0;">
                ℹ️ <b>備援模式說明：</b> 今日檢索結果皆未通過嚴格的兒科內分泌與黑名單篩選，以下為您挑選最多 3 篇原文提供 AI 摘要參考。
            </div><br>
            """
        
        # 開頭統一顯示一次提示
        full_html += """
        <div style="background-color: #f8f9fa; padding: 10px; border-left: 4px solid #0d6efd; margin: 15px 0;">
            💡 <b>補摘要提示：</b> 可直接複製該篇標題與連結傳給 AI，並附上指示：<br>
            <code>幫我針對這篇論文產出 3 點臨床 Takeaways：[標題] ([網址])</code>
        </div><br>
        """

        for paper in sorted_papers:
            if paper["pmid"] in selected_ids:
                full_html += summarize_with_gemini(paper)
                time.sleep(18)
            else:
                full_html += f"<h3>📌 {paper['title']}</h3><p>🔗 <a href='{paper['url']}'>{paper['url']}</a></p><hr>"

                           
        print("發送摘要信件中...")
        send_email("🌱 今日生長激素與青春期成長治療論文推播", full_html)
        
        # 轉換 HTML 為純文字並置頂寫入 Google Doc
        plain_text_for_doc = (
            full_html
            .replace("<h3>📌 ", "\n【")
            .replace("</h3>", "】")
            .replace("<p>", "")
            .replace("</p>", "")
            .replace("<b>", "")
            .replace("</b>", "")
            .replace("<hr>", "\n----------------------------------------\n")
            .replace("<ol>", "")
            .replace("</ol>", "")
            .replace("<li>", "- ")
            .replace("</li>", "")
            .replace("<a>", "")
            .replace("</a>", "")
            .replace("<code>", "")
            .replace("</code>", "")
            .replace('<div style="background-color: #f8f9fa; padding: 10px; border-left: 4px solid #0d6efd; margin: 15px 0;">', "")
            .replace('</div>', "")
        )
        append_to_google_doc(plain_text_for_doc)
        
        print("任務完成！")
