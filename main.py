import os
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

# 印出 Key 的遮罩驗證（不洩漏完整 Key，僅供檢查）
if GEMINI_KEY:
    masked_key = GEMINI_KEY[:4] + "..." + GEMINI_KEY[-4:] if len(GEMINI_KEY) > 8 else "長度過短"
    print(f"✅ 已成功讀取 GEMINI_API_KEY: {masked_key}")
    genai.configure(api_key=GEMINI_KEY)
else:
    print("❌ 警告：無法讀取 GEMINI_API_KEY，請檢查 GitHub Secrets 設定！")

def fetch_pubmed_papers():
    # 搜尋語法：頂尖兒科期刊 + 新生兒/急重症/病例報告 (近 2 天)
    query = '((Pediatrics[Journal] OR "Lancet Child Adolesc Health"[Journal] OR "JAMA Pediatr"[Journal] OR Neonatology[Title/Abstract] OR "Pediatric Intensive Care"[Title/Abstract] OR "Case Reports"[pt]) AND "last 2 days"[dp])'
    url = f"https://eutils.ncbi.nlm.nih.gov/entrez/eutils/esearch.fcgi?db=pubmed&term={query}&retmode=json&retmax=5"
    
    res = requests.get(url).json()
    id_list = res.get("esearchresult", {}).get("idlist", [])
    
    if not id_list:
        return []

    ids_str = ",".join(id_list)
    summary_url = f"https://eutils.ncbi.nlm.nih.gov/entrez/eutils/efetch.fcgi?db=pubmed&id={ids_str}&retmode=xml"
    xml_res = requests.get(summary_url)
    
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
    
    # 輪詢嘗試各種相容的模型名稱
    # 更新為目前官方支援的最新模型清單
    models_to_try = [
        "gemini-1.5-flash",
        "gemini-1.5-flash-latest",
        "gemini-1.5-pro",
        "gemini-2.5-flash"
    ]
    
    last_error = ""
    for model_name in models_to_try:
        try:
            model = genai.GenerativeModel(model_name)
            response = model.generate_content(prompt)
            if response and response.text:
                return response.text
        except Exception as e:
            last_error = str(e)
            continue
            
    return f"<h3>📌 {paper['title']}</h3><p>🔗 <a href='{paper['url']}'>{paper['url']}</a></p><p>（AI 摘要生成失敗：{last_error}）</p><hr>"

def send_email(subject, html_content):
    msg = MIMEMultipart("alternative")
    msg["Subject"] = subject
    msg["From"] = SENDER_EMAIL
    msg["To"] = RECEIVER_EMAIL

    part = MIMEText(html_content, "html")
    msg.attach(part)

    with smtplib.SMTP_SSL("smtp.gmail.com", 465) as server:
        server.login(SENDER_EMAIL, SENDER_PASSWORD)
        server.sendmail(SENDER_EMAIL, RECEIVER_EMAIL, msg.as_string())

if __name__ == "__main__":
    papers = fetch_pubmed_papers()
    if not papers:
        send_email("🩺 今日兒科最新論文摘要 - 暫無更新", "<p>過去 48 小時內尚無符合條件的最新重點論文。</p>")
    else:
        full_html = "<h2>🩺 今日最新兒科重點論文摘要 (PubMed)</h2><br>"
        for paper in papers:
            full_html += summarize_with_gemini(paper)
        
        send_email("🩺 今日兒科最新重點論文推播", full_html)
