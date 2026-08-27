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

if GEMINI_KEY:
    genai.configure(api_key=GEMINI_KEY)

def fetch_pubmed_papers():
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

def get_working_model():
    """自動向 API 查詢帳號可用的生成模型，避免硬編碼 404 錯誤"""
    try:
        available_models = []
        for m in genai.list_models():
            if 'generateContent' in m.supported_generation_methods:
                available_models.append(m.name)
        
        # 優先選擇 flash 類型的輕量模型，若無則選第一個可用模型
        for m in available_models:
            if 'flash' in m:
                return m
        if available_models:
            return available_models[0]
    except Exception as e:
        print(f"自動取得模型清單失敗: {e}")
    
    # 萬一連線查詢失敗，使用預設退路名稱
    return "gemini-2.0-flash"

def summarize_with_gemini(paper, target_model):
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
    
    try:
        model = genai.GenerativeModel(target_model)
        response = model.generate_content(prompt)
        if response and response.text:
            return response.text
    except Exception as e:
        return f"<h3>📌 {paper['title']}</h3><p>🔗 <a href='{paper['url']}'>{paper['url']}</a></p><p>（AI 摘要生成失敗 [{target_model}]：{e}）</p><hr>"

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
        # 動態偵測可用的模型
        active_model = get_working_model()
        print(f"🤖 系統自動選擇的 Gemini 模型為: {active_model}")
        
        full_html = "<h2>🩺 今日最新兒科重點論文摘要 (PubMed)</h2><br>"
        for paper in papers:
            full_html += summarize_with_gemini(paper, active_model)
        
        send_email("🩺 今日兒科最新重點論文推播", full_html)
