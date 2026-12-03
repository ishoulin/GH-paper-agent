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
    # 完整涵蓋兒科、罕病與遺傳學核心檢索條件
    query = (
        '('
        '("Pediatrics"[Journal] OR "Lancet Child Adolesc Health"[Journal] OR "JAMA Pediatr"[Journal] OR '
        '"Pediatr Infect Dis J"[Journal] OR "Pediatr Res"[Journal] OR "Genet Med"[Journal] OR '
        '"Am J Med Genet A"[Journal] OR "J Med Genet"[Journal] OR "Orphanet J Rare Dis"[Journal]) '
        'OR '
        '("Pediatric Intensive Care"[Title/Abstract] OR "Neonatology"[Title/Abstract] OR "Pediatric"[Title/Abstract] OR '
        '"Pediatrics"[Title/Abstract] OR "Neonatal"[Title/Abstract] OR "Infant"[Title/Abstract] OR "Child"[Title/Abstract] OR '
        '"Rare Disease"[Title/Abstract] OR "Rare Diseases"[Title/Abstract] OR "Inborn Errors of Metabolism"[Title/Abstract] OR '
        '"Genetic Testing"[Title/Abstract] OR "Exome Sequencing"[Title/Abstract] OR "Genome Sequencing"[Title/Abstract] OR '
        '"Congenital"[Title/Abstract] OR "Genetic Variant"[Title/Abstract])'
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
            title = title_elem.text if (title_elem is not None and title_elem.text) else "無標題"
            
            abstract_elem = article.findall(".//AbstractText")
            abstract = " ".join([a.text for a in abstract_elem if a.text]) if abstract_elem else "無摘要內容"
            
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

def is_pediatric_and_gene(paper):
    """ 檢查論文是否同時涵蓋「兒科/新生兒」與「基因/遺傳」，並排除心臟與腫瘤主題 """
    text = (paper['title'] + " " + paper['abstract']).lower()
    
    # 1. 【黑名單】心臟與腫瘤相關關鍵字（命中任何一個直接排除，不佔 AI 摘要額度）
    exclude_keywords = [
        # 心臟相關
        "cardiac", "heart", "coronary", "ventricular", "atrial", 
        "myocardial", "congenital heart disease", "chd", "cardiomyopathy",
        # 腫瘤/癌症相關
        "cancer", "tumor", "tumors", "oncology", "leukemia", "lymphoma", 
        "carcinoma", "sarcoma", "neoplasm", "neoplasms", "malignant", 
        "malignancy", "metastatic", "chemotherapy",
        # 心理學/精神醫學相關
        "psychology", "psychological", "psychiatry", "psychiatric", 
        "mental health", "depression", "anxiety", "schizophrenia", 
        "psychosis", "psychotherapy", "cognitive behavioral",
        # 社會學/社會科學相關
        "sociology", "sociological", "social science", "socioeconomic", 
        "demographic", "demographics", "public health", "epidemiology", 
        "health disparities", "health policy",
        # 骨科與外科手術相關
        "fracture", "fractures","surgery", "surgical", "osteotomy", 
        "arthroplasty", "fixation",
        # 藥物動力學相關
        "pharmacokinetics", "pharmacokinetic", "pharmacodynamics", "pharmacodynamic",
        "pk/pd", "bioavailability", "clearance", "half-life",
        # 哺乳與母乳相關
        "breastfeeding", "breast-feeding", "breast feeding",
        # 瘧原蟲與瘧疾相關
        "plasmodium", "malaria", "antimalarial",
        # 病人安全與醫療品質管理相關
        "patient safety", "medication error", "medication errors", "medical error", "medical errors",
        "quality improvement",
        # Toolkit 相關
        "toolkit", "toolkits", "tool kit", "tool kits",
        # 評分表、量表與問卷相關
        "rating scale", "questionnaire", "questionnaires", "scale validation",
        # 動物實驗相關
        "mouse", "mice", "murine", "rat", "rats", "zebrafish",
        "drosophila", "animal model", "animal models", "in vivo",
        # 同儕支持與互助團體相關
        "peer support", "peer-support", "peer mentoring", "peer mentor",
        "support group", "support groups", "family support",
        # 計算擬人化與擬人 AI/機器人相關
        "computational anthropomorphic", "anthropomorphic", "anthropomorphism",
        "social robot", "social robots", "companion robot", "virtual human",
        "digital human", "human-like ai", "embodied ai",
        # 幸福感與生活品質相關
        "well-being", "well being", "wellbeing", "happiness",
        "quality of life", "life satisfaction", "subjective well-being"        
    ]
    
    if any(ex_kw in text for ex_kw in exclude_keywords):
        return False  
    
    # 2. 兒科關鍵字集
    pedia_keywords = [
        "pediatric", "pediatrics", "paediatric", "paediatrics",
        "child", "children", "infant", "infants", "neonatal",
        "neonate", "neonates", "newborn", "newborns", "adolescent"
    ]
    
    # 3. 基因關鍵字集
    gene_keywords = [
        "gene", "genes", "genetic", "genetics", "genomic", "genomics",
        "dna", "rna", "mutation", "mutations", "variant", "variants",
        "exome", "genome", "chromosom", "hereditary", "inborn error",
        "sequencing", "pathogenic", "allele", "genotype", "phenotype"
    ]
    
    has_pedia = any(kw in text for kw in pedia_keywords)
    has_gene = any(kw in text for kw in gene_keywords)
    
    return has_pedia and has_gene

def summarize_with_gemini(paper):
    prompt = f"""
    你是一位專業的兒科與遺傳醫學助理。請閱讀以下論文題目與摘要，輸出繁體中文摘要。
    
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
        payload_text = f"====================\n 📅 執行日期: {today_str}\n====================\n" + content_text + "\n\n----------------------------------------\n\n"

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
    print("開始抓取 PubMed 兒科與罕病遺傳論文...")
    papers = fetch_pubmed_papers()
    if not papers:
        print("未抓到符合條件的論文，發送系統每日回報信件...")
        empty_html = """
        <h2>🩺 今日兒科與罕病遺傳論文推播</h2>
        <p>👋 您好！系統今日已準時為您檢索 PubMed 資料庫。</p>
        <p>🔍 <b>檢索結果</b>：過去 48 小時內，兒科、新生兒、罕見疾病與遺傳學領域尚無符合條件的最新重點文獻發表。</p>
        <p>⚡ 系統運作一切正常，明天半夜 03:25 將繼續為您追蹤最新學術動態！</p>
        """
        send_email("🩺 今日兒科與罕病遺傳論文摘要 - 系統每日回報（本日暫無更新）", empty_html)
        append_to_google_doc("本日檢索無符合條件的最新重點文獻發表。")
    else:
        print(f"成功抓到 {len(papers)} 篇論文，開始進行雙重關鍵字篩選與心腫黑名單過濾...")
        
        target_papers = [p for p in papers if is_pediatric_and_gene(p)]
        other_papers = [p for p in papers if not is_pediatric_and_gene(p)]
        
        # 💡 優先排序：在符合條件的論文中，有提到 "syndrome" 的排在最前面優先摘要
        target_papers.sort(key=lambda p: 0 if "syndrome" in (p['title'] + " " + p['abstract']).lower() else 1)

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
                        
        full_html = "<h2>🩺 今日最新兒科與罕病遺傳重點論文摘要 (PubMed)</h2>"
        
        if not target_papers:
            full_html += """
            <div style="background-color: #fff3cd; padding: 10px; border-left: 4px solid #ffc107; margin: 15px 0;">
                ℹ️ <b>備援模式說明：</b> 今日檢索結果皆未通過嚴格的兒科基因與黑名單篩選，以下為您挑選最多 3 篇原文提供 AI 摘要參考。
            </div><br>
            """
        
        # 開頭統一顯示一次提示
        full_html += """
        <div style="background-color: #f8f9fa; padding: 10px; border-left: 4px solid #0d6efd; margin: 15px 0;">
            💡 <b>補摘要提示：</b> 可直接複製該篇標題與連結傳給 AI，並附上指示：<br>
            <code>幫我針對這篇論文產出 3 點臨床 Takeaways：[標題] ([網址])</code>
        </div><br>
        """
        
        MAX_SUMMARY_COUNT = 5
        summary_counter = 0

        for paper in sorted_papers:
            if paper["pmid"] in selected_ids:
                full_html += summarize_with_gemini(paper)
                time.sleep(18)
            else:
                full_html += f"<h3>📌 {paper['title']}</h3><p>🔗 <a href='{paper['url']}'>{paper['url']}</a></p><hr>"

                           
        print("發送摘要信件中...")
        send_email("🩺 今日兒科與罕病遺傳論文推播", full_html)
        
        # 轉換 HTML 為純文字並置頂寫入 Google Doc
        plain_text_for_doc = full_html.replace("<h3>📌 ", "\n【").replace("</h3>", "】").replace("<p>", "").replace("</p>", "").replace("<b>", "").replace("</b>", "").replace("<hr>", "\n----------------------------------------\n").replace("<ol>", "").replace("</ol>", "").replace("<li>", "- ").replace("</li>", "").replace("<a>", "").replace("</a>", "").replace("<code>", "").replace("</code>", "").replace('<div style="background-color: #f8f9fa; padding: 10px; border-left: 4px solid #0d6efd; margin: 15px 0;">', "").replace('</div>', "")
        append_to_google_doc(plain_text_for_doc)
        
        print("任務完成！")
