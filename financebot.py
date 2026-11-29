# 福生无量天尊
from openai import OpenAI
import feedparser
import requests
from newspaper import Article
from datetime import datetime
import time
import pytz
import os

# ============ 密钥自检（启动即明确报错，避免"秒退"看不出原因）============
openai_api_key = os.getenv("OPENAI_API_KEY")
server_chan_keys_env = os.getenv("SERVER_CHAN_KEYS")

missing = []
if not openai_api_key:
    missing.append("OPENAI_API_KEY（DeepSeek API Key）")
if not server_chan_keys_env:
    missing.append("SERVER_CHAN_KEYS（Server酱 SendKey）")
if missing:
    raise ValueError(
        "以下环境变量未设置: " + "、".join(missing) +
        "。请在 GitHub 仓库 Settings -> Secrets and variables -> Actions 中添加同名 Secret。"
    )
server_chan_keys = [k.strip() for k in server_chan_keys_env.split(",") if k.strip()]
if not server_chan_keys:
    raise ValueError("SERVER_CHAN_KEYS 为空或格式错误，请用英文逗号分隔 SendKey。")

openai_client = OpenAI(api_key=openai_api_key, base_url="https://api.deepseek.com/v1")

# RSS源地址列表（已移除失效源：36氪返回HTML、香港经济日报与BBC当前不可达）
rss_feeds = {
    "💲 华尔街见闻": {
        "华尔街见闻": "https://dedicated.wallstreetcn.com/rss.xml",
    },
    "🇨🇳 中国经济": {
        "东方财富": "http://rss.eastmoney.com/rss_partener.xml",
        "百度股票焦点": "http://news.baidu.com/n?cmd=1&class=stock&tn=rss&sub=0",
        "中新网": "https://www.chinanews.com.cn/rss/finance.xml",
        "国家统计局-最新发布": "https://www.stats.gov.cn/sj/zxfb/rss.xml",
    },
    "🇺🇸 美国经济": {
        "华尔街日报 - 经济": "https://feeds.content.dowjones.io/public/rss/WSJcomUSBusiness",
        "华尔街日报 - 市场": "https://feeds.content.dowjones.io/public/rss/RSSMarketsMain",
        "MarketWatch美股": "https://www.marketwatch.com/rss/topstories",
        "ETF Trends": "https://www.etftrends.com/feed/",
    },
}

# 获取北京时间
def today_date():
    return datetime.now(pytz.timezone("Asia/Shanghai")).date()

# 爬取网页正文 (用于 AI 分析，但不展示)
def fetch_article_text(url):
    try:
        print(f"📰 正在爬取文章内容: {url}")
        article = Article(url)
        article.download()
        article.parse()
        text = article.text[:1500]  # 限制长度，防止超出 API 输入限制
        if not text:
            print(f"⚠️ 文章内容为空: {url}")
        return text
    except Exception as e:
        print(f"❌ 文章爬取失败: {url}，错误: {e}")
        return "（未能获取文章正文）"

# 添加 User-Agent 头
def fetch_feed_with_headers(url):
    headers = {
        'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/91.0.4472.124 Safari/537.36'
    }
    return feedparser.parse(url, request_headers=headers)

# 自动重试获取 RSS
def fetch_feed_with_retry(url, retries=3, delay=5):
    for i in range(retries):
        try:
            feed = fetch_feed_with_headers(url)
            if feed and hasattr(feed, 'entries') and len(feed.entries) > 0:
                return feed
        except Exception as e:
            print(f"⚠️ 第 {i+1} 次请求 {url} 失败: {e}")
            time.sleep(delay)
    print(f"❌ 跳过 {url}, 尝试 {retries} 次后仍失败。")
    return None

# 把链接统一成 https，并去掉会被 Markdown 误解析的字符（微信里更可靠）
def normalize_link(link):
    link = (link or "").strip()
    if link.startswith("http://"):
        link = "https://" + link[len("http://"):]
    return link.replace(" ", "%20")

# 获取RSS内容（爬取正文但不展示）
def fetch_rss_articles(rss_feeds, max_articles=5):
    news_data = {}
    analysis_text = ""

    for category, sources in rss_feeds.items():
        category_content = ""
        for source, url in sources.items():
            print(f"📡 正在获取 {source} 的 RSS 源: {url}")
            feed = fetch_feed_with_retry(url)
            if not feed:
                print(f"⚠️ 无法获取 {source} 的 RSS 数据")
                continue
            print(f"✅ {source} RSS 获取成功，共 {len(feed.entries)} 条新闻")

            articles = []
            for entry in feed.entries[:max_articles]:
                title = (entry.get('title', '无标题') or '无标题').strip()
                link = normalize_link(entry.get('link', '') or entry.get('guid', ''))
                if not link:
                    print(f"⚠️ {source} 的新闻 '{title}' 没有链接，跳过")
                    continue

                # 爬取正文用于分析（不展示）
                article_text = fetch_article_text(link)
                analysis_text += f"【{title}】\n{article_text}\n\n"

                print(f"🔹 {source} - {title} 获取成功")
                # 微信对 Markdown 内联链接支持很差，改为"标题 + 独立 URL"两行，
                # 微信会自动把独立 URL 识别成可点击链接。
                articles.append(f"- **{title}**\n  {link}")

            if articles:
                category_content += f"### {source}\n" + "\n".join(articles) + "\n\n"

        news_data[category] = category_content

    return news_data, analysis_text

# AI 生成内容摘要（基于爬取的正文）
def summarize(text):
    completion = openai_client.chat.completions.create(
        model="deepseek-chat",
        messages=[
            {"role": "system", "content": """
             你是一名专业的财经新闻分析师，请根据以下新闻内容，按照以下步骤完成任务：
             1. 提取新闻中涉及的主要行业和主题，找出近1天涨幅最高的3个行业或主题，以及近3天涨幅较高且此前2周表现平淡的3个行业/主题。（如新闻未提供具体涨幅，请结合描述和市场情绪推测热点）
             2. 针对每个热点，输出：
                - 催化剂：分析近期上涨的可能原因（政策、数据、事件、情绪等）。
                - 复盘：梳理过去3个月该行业/主题的核心逻辑、关键动态与阶段性走势。
                - 展望：判断该热点是短期炒作还是有持续行情潜力。
             3. 将以上分析整合为一篇1500字以内的财经热点摘要，逻辑清晰、重点突出，适合专业投资者阅读。
             """},
            {"role": "user", "content": text}
        ]
    )
    return completion.choices[0].message.content.strip()

# 发送微信推送
def send_to_wechat(title, content):
    for key in server_chan_keys:
        url = f"https://sctapi.ftqq.com/{key}.send"
        # 用 json 提交，避免表单编码导致中文乱码
        try:
            response = requests.post(url, json={"title": title, "desp": content}, timeout=15)
            result = {}
            try:
                result = response.json()
            except Exception:
                pass
            code = result.get("code")
            # Server酱成功时 code=0；HTTP 200 不代表推送成功
            if response.ok and code == 0:
                print(f"✅ 推送成功: {key}")
            else:
                print(f"❌ 推送失败: {key}, HTTP {response.status_code}, 响应: {response.text}")
        except Exception as e:
            print(f"❌ 推送异常: {key}, {type(e).__name__}: {e}")


if __name__ == "__main__":
    today_str = today_date().strftime("%Y-%m-%d")

    # 每个网站获取最多 5 篇文章
    articles_data, analysis_text = fetch_rss_articles(rss_feeds, max_articles=5)

    if not analysis_text.strip():
        raise RuntimeError("所有 RSS 源均未取到内容，终止推送以避免发送空消息。")

    # AI生成摘要
    summary = summarize(analysis_text)

    # 生成推送内容
    final_summary = f"📅 **{today_str} 财经新闻摘要**\n\n✍️ **今日分析总结：**\n{summary}\n\n---\n\n"
    for category, content in articles_data.items():
        if content.strip():
            final_summary += f"## {category}\n{content}\n\n"

    # 推送到多个server酱key
    send_to_wechat(title=f"📌 {today_str} 财经新闻摘要", content=final_summary)
