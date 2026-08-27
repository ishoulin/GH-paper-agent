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

if GEMINI_KEY:
    genai.configure(api_key=GEMINI_KEY)

def fetch_pubmed_papers():
    # 嚴格兒科語法：確保所有關鍵字皆在括號內，並與 last 2 days 連接
    query = '(("Pediatrics"[Journal] OR "Lancet Child Adolesc Health"[Journal] OR "JAMA Pediatr"[Journal] OR "Pediatr Infect Dis J"[Journal] OR "Pediatr Res"[Journal] OR "Pediatric Intensive Care"[Title/Abstract] OR "Neonatology"[Title/Abstract] OR "Pediatric"[Title/Abstract] OR "Pediatrics"[Title/Abstract] OR "Neonatal"[Title/Abstract] OR "Infant"[Title/Abstract] OR "Child"[Title/Abstract]) AND "last 2 days"[dp])'
    url = f"https://eutils.ncbi.nlm.nih.gov/entrez/eutils/esearch.fcgi?db=pubmed&term={query}&retmode=json&retmax=5"
    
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

def summarize_with_gemini(paper):
    prompt = f"""
    你是一位專業的兒科醫學助理。請閱讀以下論文題目與摘要，輸出繁體中文摘要。
    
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
    
    # 加入重試機制（最多嘗試 2 次）
    for attempt in range(2):
        try:
            model = genai.GenerativeModel(model_name)
            # 將 timeout 延長至 30 秒，大幅降低 504 連線逾時機率
            response = model.generate_content(prompt, request_options={"timeout": 30})
            if response and response.text:
                return response.text
        except Exception as e:
            last_error = str(e)
            time.sleep(2) # 失敗時暫停 2 秒再重試
            continue
            
    return f"<h3>📌 {paper['title']}</h3><p>🔗 <a href='{paper['url']}'>{paper['url']}</a></p><p>（AI 摘要生成失敗：{last_error}）</p><hr>"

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

if __name__ == "__main__":
    print("開始抓取 PubMed 論文...")
    papers = fetch_pubmed_papers()
    if not papers:
        print("未抓到論文或連線逾時，發送通知信...")
        send_email("🩺 今日兒科最新論文摘要 - 暫無更新", "<p>過去 48 小時內尚無符合條件的最新重點論文。</p>")
    else:
        print(f"成功抓到 {len(papers)} 篇論文，開始生成 AI 摘要...")
        full_html = "<h2>🩺 今日最新兒科重點論文摘要 (PubMed)</h2><br>"
        for paper in papers:
            full_html += summarize_with_gemini(paper)
        
        print("發送摘要信件中...")
        send_email("🩺 今日兒科最新重點論文推播", full_html)
        print("任務完成！")
