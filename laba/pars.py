
import time
import csv
import logging
import functools
from datetime import datetime
from typing import List, Dict, Optional
from selenium import webdriver
from selenium.webdriver.common.by import By
from selenium.webdriver.common.keys import Keys
from selenium.webdriver.chrome.options import Options
from selenium.webdriver.chrome.service import Service
from webdriver_manager.chrome import ChromeDriverManager
import pandas as pd
import matplotlib.pyplot as plt
import re
import os

  


LOG_FILE = "sj_parser.log"
logging.basicConfig(
    filename=LOG_FILE,
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
console = logging.StreamHandler()
console.setLevel(logging.INFO)
formatter = logging.Formatter("%(asctime)s | %(levelname)s | %(message)s", "%H:%M:%S")
console.setFormatter(formatter)
logging.getLogger().addHandler(console)

def log_time(func):
    
    @functools.wraps(func)
    def wrapper(*args, **kwargs):
        start = time.time()
        logging.info(f"{func.__name__} - start")
        try:
            result = func(*args, **kwargs)
            return result
        finally:
            elapsed = time.time() - start
            logging.info(f"{func.__name__} - finished in {elapsed:.2f}s")
    return wrapper


def clean_text(s: Optional[str]) -> str:
    if not s:
        return ""
    return ' '.join(s.split()).strip()

salary_pattern = re.compile(r'([\d\s\u00A0]+)')  

def parse_salary(raw: str) -> Dict[str, Optional[int]]:
    
    if not raw:
        return {"min": None, "max": None, "currency": None, "raw": raw}
    txt = raw.replace('\u00A0', ' ')
    
    txt_low = None
    txt_high = None
    raw_lower = txt.lower()
    
    nums = salary_pattern.findall(txt)
    nums = [int(re.sub(r'\s+', '', n)) for n in nums if n.strip()] if nums else []
    if '—' in txt or '-' in txt or '–' in txt:
        if len(nums) >= 2:
            txt_low, txt_high = nums[0], nums[1]
    elif raw_lower.startswith('от'):
        if nums:
            txt_low = nums[0]
    elif raw_lower.startswith('до'):
        if nums:
            txt_high = nums[0]
    else:
        if len(nums) == 1:
            txt_low = txt_high = nums[0]
        elif len(nums) >= 2:
            txt_low, txt_high = nums[0], nums[1]

    currency = None
    if 'руб' in raw_lower or 'р' in raw_lower or 'руб.' in raw_lower:
        currency = 'RUB'
    
    return {"min": txt_low, "max": txt_high, "currency": currency, "raw": raw}




@log_time
def start_driver(headless: bool = True, user_agent: Optional[str] = None):
    chrome_options = Options()
    if headless:
        chrome_options.add_argument("--headless=new")
    chrome_options.add_argument("--no-sandbox")
    chrome_options.add_argument("--disable-dev-shm-usage")
    if user_agent:
        chrome_options.add_argument(f"user-agent={user_agent}")
    service = Service(ChromeDriverManager().install())
    driver = webdriver.Chrome(service=service, options=chrome_options)
    driver.set_window_size(1200, 800)
    return driver



@log_time
def parse_list_page(driver, url: str) -> List[Dict]:
    logging.info(f"Open page {url}")
    driver.get(url)
    time.sleep(2)  # создаем вид этики
    items = []
    cards = driver.find_elements(By.CLASS_NAME, "f-test-search-result-item")  
    if not cards:
        cards = driver.find_elements(By.XPATH, "/html/body/div/div/div/div[1]/div[4]/div/div[2]/div[1]")
    logging.info(f"Found {len(cards)} vacancy cards on page")
    for c in cards:
        try:
            title_el = c.find_element(By.CSS_SELECTOR, "a[target='_blank']")  # примерный
            title = clean_text(title_el.text)
            link = title_el.get_attribute("href")
        except Exception:
            title = ""
            link = ""
        try:
            company_el = c.find_element(By.CSS_SELECTOR, "span.f-test-text-vacancy-item-company-name")
            company = clean_text(company_el.text)
        except Exception:
            company = ""
        try:
            location_el = c.find_element(By.CSS_SELECTOR, "[class*='wDNBJ _3ixqx _3uDFj _2KByL']")
            location = clean_text(location_el.text)
        except Exception:
            location = ""
        try:
            salary_el = c.find_element(By.CLASS_NAME, "f-test-text-company-item-salary")
            salary_raw = clean_text(salary_el.text)
        except Exception:
            salary_raw = ""
        item = {
            "title": title,
            "company": company,
            "location": location,
            "salary_raw": salary_raw,
            "link": link,
            "scrape_time": datetime.utcnow().isoformat()
        }
        items.append(item)
    return items


@log_time
def parse_vacancy_page(driver, url: str) -> Dict:
    driver.get(url)
    time.sleep(1.5)
    data = {"description": ""}
    try:
        desc = driver.find_element(By.CSS_SELECTOR, "div.f-test-vacancy-description")
        data["description"] = clean_text(desc.text)
    except Exception:
        data["description"] = ""
    return data


@log_time
def crawl_section(start_url: str, max_pages: int = 5, headless: bool = True, follow_links: bool = False) -> pd.DataFrame:
    driver = start_driver(headless=headless, user_agent="Mozilla/5.0 (compatible; SJParser/1.0)")
    all_items = []
    try:
        driver.get(start_url)
        for page in range(1, max_pages + 1):
            logging.info(f"Parsing page {page}/{max_pages}")
            page_items = parse_list_page(driver, driver.current_url)
            
            if follow_links:
                for it in page_items: 
                    if it.get("link"):
                        try:
                            extra = parse_vacancy_page(driver, it["link"])
                            it.update(extra)
                        except Exception as e:
                            logging.exception("Error parsing vacancy page")
                            time.sleep(1)
            all_items.extend(page_items)

            
            try:
                next_btn = driver.find_element(By.XPATH, "//*[contains(text(), 'Дальше')]")
                next_btn.click()
                time.sleep(1)
            except Exception:
                logging.info("No countucontinue button found, stopping process")
                break

            time.sleep(2)
    finally:
        driver.quit()

    df = pd.DataFrame(all_items)
    logging.info(f"Collected total {len(df)} rows before cleaning")
    df_cleaned = clean_dataframe(df)
    return df_cleaned



@log_time
def clean_dataframe(df: pd.DataFrame) -> pd.DataFrame:
    if df.empty:
        return df
    df = df.copy()
    df = df.dropna(how="all")
    for col in ["title", "company", "location", "salary_raw", "link", "scrape_time"]:
        if col in df.columns:
            df[col] = df[col].fillna("").astype(str).apply(clean_text)
    df["dupe_key"] = (df.get("title", "") + "|" + df.get("company", "") + "|" + df.get("location", ""))
    before = len(df)
    df = df.drop_duplicates(subset=["dupe_key"])
    logging.info(f"Removed {before - len(df)} duplicate rows")
    df = df.drop(columns=["dupe_key"])
    sal_parsed = df["salary_raw"].apply(parse_salary)
    sal_df = pd.DataFrame(list(sal_parsed))
    df = pd.concat([df.reset_index(drop=True), sal_df.reset_index(drop=True)], axis=1)
    df = df[~((df["title"] == "") & (df["company"] == ""))]
    df["min"] = pd.to_numeric(df["min"], errors="coerce")
    df["max"] = pd.to_numeric(df["max"], errors="coerce")
    df["min"] = df.apply(lambda r: r["max"] if pd.isna(r["min"]) and not pd.isna(r["max"]) else r["min"], axis=1)
    df["avg_salary"] = df[["min", "max"]].mean(axis=1)
    df = df.sort_values(by="avg_salary", ascending=False, na_position="last").reset_index(drop=True)
    logging.info(f"Cleaned dataset size: {len(df)}")
    return df

@log_time
def export_results(df: pd.DataFrame, csv_path: str = "vacancies.csv", plots_dir: str = "plots"):
    os.makedirs(plots_dir, exist_ok=True)
    df.to_csv(csv_path, index=False, encoding="utf-8-sig")
    logging.info(f"Saved CSV to {csv_path}")

    if "avg_salary" in df.columns and not df["avg_salary"].dropna().empty:
        plt.figure(figsize=(8,5))
        df["avg_salary"].dropna().hist(bins=30)
        plt.title("Распределение средней зарплаты")
        plt.xlabel("Средняя зарплата (RUB)")
        plt.ylabel("Число вакансий")
        p1 = os.path.join(plots_dir, "salary_hist.png")
        plt.savefig(p1, bbox_inches="tight", dpi=150)
        plt.close()
        logging.info(f"Saved plot {p1}")

    if "company" in df.columns and not df["company"].empty:
        top_comp = df["company"].value_counts().head(20)
        plt.figure(figsize=(8,6))
        top_comp.plot(kind="barh")
        plt.title("Top компаний по числу вакансий")
        plt.xlabel("Число вакансий")
        plt.gca().invert_yaxis()
        p2 = os.path.join(plots_dir, "top_companies.png")
        plt.tight_layout()
        plt.savefig(p2, bbox_inches="tight", dpi=150)
        plt.close()
        logging.info(f"Saved plot {p2}")


if __name__ == "__main__":
    START_URL = os.getenv("SJ_START_URL", "https://www.superjob.ru/vacancy/search/?geo%5Bt%5D%5B0%5D=4")
    MAX_PAGES = int(os.getenv("SJ_MAX_PAGES", "3"))
    df = crawl_section(START_URL, max_pages=MAX_PAGES, headless=True, follow_links=False)
    export_results(df, csv_path="vacancies.csv", plots_dir="plots")
    logging.info("Done")
