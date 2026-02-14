"""
SWIFT信用证AI制单系统 - 完整版
既可以作为命令行程序运行，也可以作为Streamlit Web应用运行

命令行运行: python 信用证制单系统.py
Web运行: streamlit run 信用证制单系统.py
"""

import re
import datetime
import json
import time
import html
import textwrap
import sys
import os
from typing import Dict, Optional, List, Set, Any

# ==================== 配置部分 ====================

SYSTEM_CONFIG = {
    "system_name": "SWIFT LC AI Review System",
    "version": "1.0.0",
    "language": "Python",
    "encoding": "UTF-8",
    "ai": {
        "enable_fuzzy_match": True,
        "similarity_threshold": 0.80
    },
    "log": {
        "level": "INFO",
        "path": "./logs/system.log"
    },
    "document": {
        "invoice": True,
        "packing_list": True,
        "bill_of_lading": True,
        "insurance": True,
        "certificate_of_origin": True,
        "draft": True,
        "beneficiary_statement": True,
        "inspection_certificate": True
    }
}

# ==================== SWIFT LC字段定义 ====================

FIELD_DEFS = [
    {"tag": "20", "name": "Documentary Credit Number", "required": True},
    {"tag": "27", "name": "Sequence of Total", "required": True},
    {"tag": "31C", "name": "Date of Issue", "required": True},
    {"tag": "31D", "name": "Date and Place of Expiry", "required": True},
    {"tag": "32B", "name": "Currency Code, Amount", "required": True},
    {"tag": "39A", "name": "Percentage Credit Amount Tolerance", "required": False},
    {"tag": "39B", "name": "Maximum Credit Amount", "required": False},
    {"tag": "39C", "name": "Additional Amount Covered", "required": False},
    {"tag": "40A", "name": "Form of Documentary Credit", "required": True},
    {"tag": "41A/D", "name": "Available with... by...", "required": True},
    {"tag": "42A", "name": "Drawee", "required": False},
    {"tag": "42C", "name": "Drafts at...", "required": False},
    {"tag": "42M", "name": "Mixed Payment Details", "required": False},
    {"tag": "42P", "name": "Deferred Payment Details", "required": False},
    {"tag": "43P", "name": "Partial Shipments", "required": False},
    {"tag": "43T", "name": "Transshipment", "required": False},
    {"tag": "44A", "name": "Loading on Board/Dispatch", "required": False},
    {"tag": "44B", "name": "For Transportation to...", "required": False},
    {"tag": "44C", "name": "Latest Date of Shipment", "required": False},
    {"tag": "44D", "name": "Shipment Period", "required": False},
    {"tag": "44E", "name": "Port of Loading/Airport of Departure", "required": False},
    {"tag": "44F", "name": "Port of Discharge/Airport of Destination", "required": False},
    {"tag": "45A", "name": "Description of Goods and/or Services", "required": False},
    {"tag": "46A", "name": "Documents Required", "required": False},
    {"tag": "47A", "name": "Additional Conditions", "required": False},
    {"tag": "48", "name": "Period for Presentation", "required": False},
    {"tag": "49", "name": "Confirmation Instructions", "required": True},
    {"tag": "50", "name": "Applicant", "required": True},
    {"tag": "51A", "name": "Applicant Bank", "required": False},
    {"tag": "53A", "name": "Reimbursement Bank", "required": False},
    {"tag": "57A", "name": "Advise Through Bank", "required": False},
    {"tag": "59", "name": "Beneficiary", "required": True},
    {"tag": "71B", "name": "Charges", "required": False},
    {"tag": "72", "name": "Sender to Receiver Information", "required": False},
    {"tag": "78", "name": "Instruction to Paying/Accepting/Negotiating Bank", "required": False},
]

# MT707专用字段
MT707_FIELDS = [
    {"tag": "20", "name": "Sender's Reference", "required": True},
    {"tag": "21", "name": "Receiver's Reference", "required": True},
    {"tag": "23", "name": "Issuing Bank's Reference", "required": False},
    {"tag": "26E", "name": "Number of Amendment", "required": False},
    {"tag": "30", "name": "Date of Amendment", "required": False},
    {"tag": "31C", "name": "Date of Issue", "required": False},
    {"tag": "31D", "name": "Date and Place of Expiry", "required": False},
    {"tag": "32B", "name": "Currency Code, Amount", "required": False},
    {"tag": "45A", "name": "Description of Goods", "required": False},
    {"tag": "46A", "name": "Documents Required", "required": False},
    {"tag": "47A", "name": "Additional Conditions", "required": False},
]


def get_field_defs(message_type: str = "MT700"):
    """根据消息类型返回字段定义"""
    if message_type == "MT707":
        return MT707_FIELDS
    return FIELD_DEFS


# ==================== 工具函数 ====================

def normalize_text(text: str) -> str:
    """文本标准化"""
    if not text:
        return ""
    text = text.upper()
    text = re.sub(r"[^A-Z0-9\s]", " ", text)
    text = re.sub(r"\s+", " ", text)
    return text.strip()


def tokenize(text: str) -> Set[str]:
    """分词"""
    normalized = normalize_text(text)
    if not normalized:
        return set()
    return set(normalized.split(" "))


def similarity_score(text_a: str, text_b: str) -> float:
    """计算文本相似度"""
    tokens_a = tokenize(text_a)
    tokens_b = tokenize(text_b)
    if not tokens_a or not tokens_b:
        return 0.0
    intersection = tokens_a.intersection(tokens_b)
    union = tokens_a.union(tokens_b)
    return round(len(intersection) / len(union), 4)


def parse_32B_safe(value32B: str):
    """解析32B字段：例如 'USD500000' / 'USD 500,000' / 'USD500000.00'"""
    if not value32B:
        return "", 0.0
    s = str(value32B).strip().replace(" ", "").replace(",", "")
    currency = s[:3] if len(s) >= 3 else ""
    amount_str = s[3:] if len(s) > 3 else ""
    try:
        amount = float(amount_str) if amount_str else 0.0
    except:
        amount = 0.0
    return currency, amount


def parse_date(date_str):
    """解析日期"""
    try:
        return datetime.datetime.strptime(date_str, "%Y%m%d")
    except:
        try:
            return datetime.datetime.strptime(date_str, "%Y-%m-%d")
        except:
            return None


def safe_text(v) -> str:
    """安全转义文本"""
    return "" if v is None else html.escape(str(v))


def safe_multiline(v) -> str:
    """安全转义多行文本"""
    return safe_text(v)


def html_block(s: str) -> str:
    """去除缩进"""
    return textwrap.dedent(s).strip()


# ==================== 日志系统 ====================

class SystemLogger:
    def __init__(self):
        self.log_file = "system.log"

    def _write(self, level, message):
        now = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        log_line = f"[{now}] [{level}] {message}\n"
        with open(self.log_file, "a", encoding="utf-8") as f:
            f.write(log_line)

    def log_info(self, message):
        self._write("INFO", message)

    def log_warning(self, message):
        self._write("WARNING", message)

    def log_error(self, message):
        self._write("ERROR", message)


# ==================== SWIFT LC解析器 ====================

class SwiftLCParser:
    """SWIFT信用证解析器"""

    def __init__(self):
        # MT700/MT707通用字段模式
        self.patterns = {
            "20": r":20:(.*?)(?=:\d{2}[A-Z]?:|$)",
            "21": r":21:(.*?)(?=:\d{2}[A-Z]?:|$)",
            "23": r":23:(.*?)(?=:\d{2}[A-Z]?:|$)",
            "26E": r":26E:(.*?)(?=:\d{2}[A-Z]?:|$)",
            "27": r":27:(.*?)(?=:\d{2}[A-Z]?:|$)",
            "30": r":30:(.*?)(?=:\d{2}[A-Z]?:|$)",
            "31C": r":31C:(.*?)(?=:\d{2}[A-Z]?:|$)",
            "31D": r":31D:(.*?)(?=:\d{2}[A-Z]?:|$)",
            "32B": r":32B:(.*?)(?=:\d{2}[A-Z]?:|$)",
            "39A": r":39A:(.*?)(?=:\d{2}[A-Z]?:|$)",
            "39B": r":39B:(.*?)(?=:\d{2}[A-Z]?:|$)",
            "39C": r":39C:(.*?)(?=:\d{2}[A-Z]?:|$)",
            "40A": r":40A:(.*?)(?=:\d{2}[A-Z]?:|$)",
            "41A": r":41A:(.*?)(?=:\d{2}[A-Z]?:|$)",
            "41D": r":41D:(.*?)(?=:\d{2}[A-Z]?:|$)",
            "42A": r":42A:(.*?)(?=:\d{2}[A-Z]?:|$)",
            "42C": r":42C:(.*?)(?=:\d{2}[A-Z]?:|$)",
            "42M": r":42M:(.*?)(?=:\d{2}[A-Z]?:|$)",
            "42P": r":42P:(.*?)(?=:\d{2}[A-Z]?:|$)",
            "43P": r":43P:(.*?)(?=:\d{2}[A-Z]?:|$)",
            "43T": r":43T:(.*?)(?=:\d{2}[A-Z]?:|$)",
            "44A": r":44A:(.*?)(?=:\d{2}[A-Z]?:|$)",
            "44B": r":44B:(.*?)(?=:\d{2}[A-Z]?:|$)",
            "44C": r":44C:(.*?)(?=:\d{2}[A-Z]?:|$)",
            "44D": r":44D:(.*?)(?=:\d{2}[A-Z]?:|$)",
            "44E": r":44E:(.*?)(?=:\d{2}[A-Z]?:|$)",
            "44F": r":44F:(.*?)(?=:\d{2}[A-Z]?:|$)",
            "45A": r":45A:([\s\S]*?)(?=:\d{2}[A-Z]?:|$)",
            "46A": r":46A:([\s\S]*?)(?=:\d{2}[A-Z]?:|$)",
            "47A": r":47A:([\s\S]*?)(?=:\d{2}[A-Z]?:|$)",
            "48": r":48:(.*?)(?=:\d{2}[A-Z]?:|$)",
            "49": r":49:(.*?)(?=:\d{2}[A-Z]?:|$)",
            "50": r":50:([\s\S]*?)(?=:\d{2}[A-Z]?:|$)",
            "51A": r":51A:(.*?)(?=:\d{2}[A-Z]?:|$)",
            "53A": r":53A:(.*?)(?=:\d{2}[A-Z]?:|$)",
            "57A": r":57A:(.*?)(?=:\d{2}[A-Z]?:|$)",
            "59": r":59:([\s\S]*?)(?=:\d{2}[A-Z]?:|$)",
            "71B": r":71B:(.*?)(?=:\d{2}[A-Z]?:|$)",
            "72": r":72:([\s\S]*?)(?=:\d{2}[A-Z]?:|$)",
            "78": r":78:([\s\S]*?)(?=:\d{2}[A-Z]?:|$)",
        }

    def parse(self, text: str) -> Dict[str, Optional[str]]:
        """解析SWIFT文本"""
        if not text or not isinstance(text, str):
            raise ValueError("Invalid SWIFT message text")

        normalized_text = self._normalize_text(text)
        fields = {}

        for field, pattern in self.patterns.items():
            value = self._extract_field(pattern, normalized_text)
            fields[field] = value

        fields["MESSAGE_TYPE"] = self._detect_message_type(normalized_text)
        return fields

    def _normalize_text(self, text: str) -> str:
        """文本规范化"""
        text = text.replace("\r\n", "\n")
        text = text.replace("\r", "\n")
        return text.strip()

    def _extract_field(self, pattern: str, text: str) -> Optional[str]:
        """提取字段"""
        match = re.search(pattern, text, re.MULTILINE | re.DOTALL)
        if match:
            return match.group(1).strip()
        return None

    def _detect_message_type(self, text: str) -> str:
        """检测消息类型"""
        if ":26E:" in text:
            return "MT707"
        return "MT700"


# ==================== 单据生成器 ====================

class InvoiceGenerator:
    """商业发票生成器"""

    def generate(self, ctx: dict) -> dict:
        currency, amount = parse_32B_safe(ctx.get("32B"))

        invoice = {
            "type": "INVOICE",
            "beneficiary": ctx.get("59", ""),
            "applicant": ctx.get("50", ""),
            "issue_date": ctx.get("31C", ""),
            "currency": currency,
            "amount": amount,
            "description": ctx.get("45A", ""),
            "lc_no": ctx.get("20", ""),
            "signature": "AUTHORIZED SIGNATURE"
        }
        return invoice


class PackingListGenerator:
    """装箱单生成器"""

    def generate(self, ctx: dict) -> dict:
        packing = {
            "type": "PACKING_LIST",
            "exporter": ctx.get("59", ""),
            "importer": ctx.get("50", ""),
            "goods": ctx.get("45A", ""),
            "package_count": 100,
            "gross_weight": "1000KG",
            "net_weight": "950KG",
            "marks": "AS PER LC",
            "signature": "AUTHORIZED SIGNATURE"
        }
        return packing


class BLGenerator:
    """提单生成器"""

    def generate(self, ctx: dict) -> dict:
        bl = {
            "type": "BILL_OF_LADING",
            "shipper": ctx.get("59", ""),
            "consignee": ctx.get("50", ""),
            "port_of_loading": ctx.get("44A", ""),
            "port_of_discharge": ctx.get("44B", ""),
            "shipment_date": ctx.get("44C", ""),
            "lc_no": ctx.get("20", ""),
            "signature": "AUTHORIZED SIGNATURE"
        }
        return bl


class InsurancePolicyGenerator:
    """保险单生成器"""

    def generate(self, ctx: dict) -> dict:
        currency, amount = parse_32B_safe(ctx.get("32B"))
        insured_amount = amount * 1.1  # 110%保险金额

        policy = {
            "type": "INSURANCE_POLICY",
            "insured": ctx.get("59", ""),
            "currency": currency,
            "insured_amount": insured_amount,
            "coverage": "ALL RISKS",
            "claims_payable_at": "DESTINATION",
            "issue_date": ctx.get("31C", ""),
            "underwriter": "INSURANCE COMPANY",
            "signature": "AUTHORIZED SIGNATURE"
        }
        return policy


class CertificateOfOriginGenerator:
    """原产地证生成器"""

    def generate(self, ctx: dict) -> dict:
        cert = {
            "type": "CERTIFICATE_OF_ORIGIN",
            "exporter": ctx.get("59", ""),
            "importer": ctx.get("50", ""),
            "origin_country": "CHINA",
            "destination_country": self._infer_destination(ctx),
            "goods": ctx.get("45A", ""),
            "issue_date": ctx.get("31C", ""),
            "issuer": "CHAMBER OF COMMERCE",
            "signature": "AUTHORIZED SIGNATURE"
        }
        return cert

    def _infer_destination(self, ctx):
        """推断目的国"""
        return "IMPORT COUNTRY"


class DraftGenerator:
    """汇票生成器"""

    def generate(self, ctx: dict) -> dict:
        currency, amount = parse_32B_safe(ctx.get("32B"))

        draft = {
            "type": "DRAFT",
            "lc_no": ctx.get("20", ""),
            "drawer": ctx.get("59", ""),
            "drawee": ctx.get("drawee", "") or ctx.get("50", ""),
            "tenor": ctx.get("tenor", "") or ctx.get("42C", "") or "AT SIGHT",
            "currency": currency,
            "amount": amount,
            "amount_in_words": ctx.get("amount_in_words", ""),
            "issue_date": ctx.get("draft_date", "") or ctx.get("31C", ""),
            "place_of_drawing": ctx.get("place_of_drawing", ""),
            "payable_at": ctx.get("payable_at", "") or ctx.get("41A", ""),
            "signature": "AUTHORIZED SIGNATURE"
        }
        return draft


class BeneficiaryStatementGenerator:
    """受益人声明生成器"""

    def generate(self, ctx: dict) -> dict:
        text = ctx.get("beneficiary_statement_text", "").strip()
        if not text:
            text = "WE HEREBY CERTIFY THAT THE GOODS HAVE BEEN SHIPPED IN STRICT ACCORDANCE WITH THE TERMS AND CONDITIONS OF THE L/C."

        stmt = {
            "type": "BENEFICIARY_STATEMENT",
            "beneficiary": ctx.get("59", ""),
            "applicant": ctx.get("50", ""),
            "lc_no": ctx.get("20", ""),
            "date": ctx.get("statement_date", "") or ctx.get("31C", ""),
            "statement": text,
            "signature": "AUTHORIZED SIGNATURE"
        }
        return stmt


class InspectionCertificateGenerator:
    """检验证书生成器"""

    def generate(self, ctx: dict) -> dict:
        cert = {
            "type": "INSPECTION_CERTIFICATE",
            "lc_no": ctx.get("20", ""),
            "inspection_company": ctx.get("inspection_company", ""),
            "inspection_date": ctx.get("inspection_date", "") or ctx.get("31C", ""),
            "applicant": ctx.get("50", ""),
            "beneficiary": ctx.get("59", ""),
            "goods": ctx.get("45A", ""),
            "result": ctx.get("inspection_result", "") or "PASSED",
            "place": ctx.get("inspection_place", ""),
            "signature": "AUTHORIZED SIGNATURE"
        }
        return cert


class DocumentRouter:
    """单据路由 - 生成所有单据"""

    def __init__(self):
        self.invoice = InvoiceGenerator()
        self.bl = BLGenerator()
        self.packing = PackingListGenerator()
        self.coo = CertificateOfOriginGenerator()
        self.insurance = InsurancePolicyGenerator()
        self.draft = DraftGenerator()
        self.beneficiary_stmt = BeneficiaryStatementGenerator()
        self.inspection = InspectionCertificateGenerator()

    def generate_all(self, ctx: dict) -> list:
        documents = []
        documents.append(self.invoice.generate(ctx))
        documents.append(self.packing.generate(ctx))
        documents.append(self.bl.generate(ctx))
        documents.append(self.coo.generate(ctx))
        documents.append(self.insurance.generate(ctx))
        documents.append(self.draft.generate(ctx))
        documents.append(self.beneficiary_stmt.generate(ctx))
        documents.append(self.inspection.generate(ctx))
        return documents


# ==================== 规则引擎 ====================

class RuleEngine:
    """基础规则引擎"""

    def check(self, document: dict, lc: dict) -> list:
        issues = []

        # 金额检查
        if document.get("amount") and lc.get("32B"):
            _, lc_amount = parse_32B_safe(lc["32B"])
            if document["amount"] > lc_amount * 1.05:  # 允许5%浮动
                issues.append({
                    "type": "AMOUNT_EXCEED",
                    "message": "Document amount exceeds LC amount tolerance"
                })

        # 日期检查
        if document.get("shipment_date") and lc.get("31D"):
            doc_date = parse_date(document["shipment_date"])
            lc_expiry = parse_date(lc["31D"][:8]) if lc["31D"] else None
            if doc_date and lc_expiry and doc_date > lc_expiry:
                issues.append({
                    "type": "DATE_EXPIRED",
                    "message": "Shipment date later than LC expiry"
                })

        return issues


class UCP600Rules:
    """UCP600规则"""

    def check_article_18_invoice(self, invoice: dict) -> list:
        issues = []
        if not invoice.get("description"):
            issues.append({"type": "UCP600_ARTICLE_18", "message": "Missing description of goods"})
        if invoice.get("amount", 0) <= 0:
            issues.append({"type": "UCP600_ARTICLE_18", "message": "Invalid invoice amount"})
        return issues

    def check_article_20_bl(self, bl: dict) -> list:
        issues = []
        if not bl.get("shipment_date"):
            issues.append({"type": "UCP600_ARTICLE_20", "message": "Missing shipment date"})
        return issues


class ISBPRules:
    """ISBP规则"""

    def check_goods_consistency(self, lc_desc: str, doc_desc: str) -> list:
        issues = []
        if lc_desc and doc_desc:
            if lc_desc.strip() not in doc_desc:
                issues.append({"type": "ISBP", "message": "Goods description inconsistent"})
        return issues


class ExtendedRuleEngine:
    """扩展规则引擎"""

    def __init__(self):
        self.ucp = UCP600Rules()
        self.isbp = ISBPRules()

    def check(self, lc: dict, document: dict) -> list:
        issues = []
        doc_type = document.get("type")

        if doc_type == "INVOICE":
            issues.extend(self.ucp.check_article_18_invoice(document))
        elif doc_type == "BILL_OF_LADING":
            issues.extend(self.ucp.check_article_20_bl(document))

        issues.extend(
            self.isbp.check_goods_consistency(
                lc.get("45A"), document.get("description") or document.get("goods")
            )
        )

        return issues


# ==================== AI复核引擎 ====================

class AIReviewEngine:
    """AI复核引擎"""

    def __init__(self, rule_engine):
        self.rule_engine = rule_engine

    def review_all(self, lc: dict, documents: list) -> dict:
        results = {}
        for document in documents:
            doc_type = document.get("type", "UNKNOWN")
            results[doc_type] = self.review_single(lc, document)
        return results

    def review_single(self, lc: dict, document: dict) -> list:
        issues = []
        issues.extend(self._run_rule_checks(lc, document))
        issues.extend(self._run_ai_checks(lc, document))
        return issues

    def _run_rule_checks(self, lc: dict, document: dict) -> list:
        try:
            return self.rule_engine.check(document, lc)
        except Exception as e:
            return [{"type": "RULE_ENGINE_ERROR", "message": str(e)}]

    def _run_ai_checks(self, lc: dict, document: dict) -> list:
        issues = []

        goods_in_lc = lc.get("45A")
        goods_in_doc = document.get("description") or document.get("goods")

        if goods_in_lc and goods_in_doc:
            score = similarity_score(goods_in_doc, goods_in_lc)
            if score < SYSTEM_CONFIG["ai"]["similarity_threshold"]:
                issues.append({
                    "type": "AI_FUZZY_MISMATCH",
                    "field": "GOODS_DESCRIPTION",
                    "similarity_score": score,
                    "message": f"Description of goods not consistent with LC (similarity: {score})"
                })

        return issues


class ComparisonEngine:
    """比对引擎 - 用于比较生成单据和用户已填单据"""

    def compare(self, generated: dict, existing: dict) -> list:
        differences = []
        for key in generated:
            gen_val = generated.get(key)
            exist_val = existing.get(key)
            if gen_val != exist_val:
                differences.append({
                    "field": key,
                    "generated": gen_val,
                    "existing": exist_val
                })
        return differences


class AIRiskScoring:
    """风险评分"""

    def score(self, issues: list) -> dict:
        score = 100
        for issue in issues:
            score -= self._penalty(issue)

        level = self._level(score)
        return {"score": max(0, score), "risk_level": level}

    def _penalty(self, issue) -> int:
        if "UCP600" in str(issue):
            return 10
        if "ISBP" in str(issue):
            return 5
        if "AMOUNT" in str(issue):
            return 15
        return 2

    def _level(self, score):
        if score >= 90:
            return "LOW"
        if score >= 70:
            return "MEDIUM"
        return "HIGH"


class ReviewEngine:
    """综合审核引擎"""

    def __init__(self):
        self.rule_engine = RuleEngine()
        self.ext_rule_engine = ExtendedRuleEngine()
        self.ai_review = AIReviewEngine(self.rule_engine)
        self.comparator = ComparisonEngine()
        self.risk_scoring = AIRiskScoring()

    def review(self, lc: dict, documents: list, existing_docs: list = None) -> dict:
        existing_docs = existing_docs or []

        # AI复核
        review_results = self.ai_review.review_all(lc, documents)

        # 收集所有问题
        all_issues = []
        for doc_type, issues in review_results.items():
            all_issues.extend(issues)

        # 扩展规则检查
        for doc in documents:
            all_issues.extend(self.ext_rule_engine.check(lc, doc))

        # 与用户已填单据比对
        comparisons = []
        for doc in documents:
            for exist in existing_docs:
                if exist.get("type") == doc.get("type"):
                    diff = self.comparator.compare(doc, exist)
                    if diff:
                        comparisons.append({
                            "type": doc.get("type"),
                            "differences": diff
                        })

        # 风险评分
        risk = self.risk_scoring.score(all_issues)

        return {
            "issues": all_issues,
            "comparisons": comparisons,
            "risk": risk,
            "review_details": review_results
        }


# ==================== 报告生成 ====================

class DiscrepancyReport:
    """不符点报告"""

    def generate(self, discrepancies: list):
        with open("discrepancy_report.txt", "w", encoding="utf-8") as f:
            for d in discrepancies:
                f.write(f"Document: {d['document']}, Issue: {d['issue']}, Detail: {d['detail']}\n")


class FinalReport:
    """最终报告"""

    def generate(self, review_result: dict):
        with open("final_report.txt", "w", encoding="utf-8") as f:
            f.write("FINAL REVIEW REPORT\n")
            f.write("=" * 50 + "\n")
            f.write(f"Risk Score: {review_result['risk']['score']} - {review_result['risk']['risk_level']}\n")
            f.write(f"Total Issues: {len(review_result['issues'])}\n\n")

            if review_result['issues']:
                f.write("ISSUES:\n")
                for i, issue in enumerate(review_result['issues'], 1):
                    f.write(f"{i}. {issue.get('message', str(issue))}\n")

            if review_result['comparisons']:
                f.write("\nCOMPARISONS WITH EXISTING DOCUMENTS:\n")
                for comp in review_result['comparisons']:
                    f.write(f"\n{comp['type']}:\n")
                    for diff in comp['differences']:
                        f.write(
                            f"  - {diff['field']}: generated='{diff['generated']}', existing='{diff['existing']}'\n")


# ==================== 用户界面类（命令行） ====================

class ConsoleUI:
    """控制台UI"""

    def show_welcome(self):
        print("=== SWIFT信用证制单系统 ===")

    def upload_lc_text(self):
        print("请输入SWIFT信用证文本（模拟）：")
        return input()

    def manual_fill_missing_fields(self, lc: dict) -> dict:
        keys_to_ask = ["20", "21", "23", "26E", "31C", "31D", "32B", "45A", "46A", "50", "59"]

        if lc.get("MESSAGE_TYPE") != "MT707":
            keys_to_ask = [k for k in keys_to_ask if k != "26E"]

        print("\n--- 信用证字段补录/确认（回车=保持原值） ---")
        for key in keys_to_ask:
            old = (lc.get(key) or "").strip()
            while True:
                print()
                new_val = input(f"{key} 当前值：{old}\n请输入 {key}（回车保持不变）: ").strip()
                final_val = old if new_val == "" else new_val

                if old == "" and final_val == "":
                    print(f"{key} 为空。若不需要请输入 SKIP 跳过，否则请重新输入。")
                    continue

                if final_val.upper() == "SKIP":
                    lc[key] = ""
                else:
                    lc[key] = final_val
                break

        return lc

    def input_extra_fields(self) -> dict:
        extra = {}
        print("\n--- 下面是补充信息（信用证里没有也没关系，可直接回车跳过） ---")
        extra["drawee"] = input("汇票-受票人 Drawee（可空，默认申请人50）: ").strip()
        extra["tenor"] = input("汇票-付款期限 Tenor（例：AT SIGHT/30 DAYS AFTER SIGHT，可空）: ").strip()
        extra["draft_date"] = input("汇票-出票日期YYYYMMDD（可空，默认31C）: ").strip()
        extra["place_of_drawing"] = input("汇票-出票地点 Place of Drawing（可空）: ").strip()
        extra["payable_at"] = input("汇票-付款地点 Payable at（可空）: ").strip()
        extra["amount_in_words"] = input("汇票-金额大写 Amount in words（可空）: ").strip()
        extra["beneficiary_statement_text"] = input("受益人声明内容（可空，用默认模板）: ").strip()
        extra["statement_date"] = input("受益人声明日期YYYYMMDD（可空，默认31C）: ").strip()
        extra["inspection_company"] = input("检验机构（如 SGS/CIQ，可空）: ").strip()
        extra["inspection_date"] = input("检验日期YYYYMMDD（可空，默认31C）: ").strip()
        extra["inspection_place"] = input("检验地点（可空）: ").strip()
        extra["inspection_result"] = input("检验结论（PASSED/FAILED，可空默认PASSED）: ").strip()
        return extra

    def show_finish(self):
        print("系统处理完成，已生成不符点报告")


# ==================== HTML渲染函数（用于Web界面） ====================

def render_invoice_html(invoice: dict) -> str:
    """渲染商业发票HTML"""
    beneficiary = safe_text(invoice.get("beneficiary", ""))
    applicant = safe_text(invoice.get("applicant", ""))
    issue_date = safe_text(invoice.get("issue_date", ""))
    currency = safe_text(invoice.get("currency", ""))
    amount = safe_text(invoice.get("amount", ""))
    desc = safe_multiline(invoice.get("description", ""))

    return html_block(f"""
<div style="width:800px;margin:auto;padding:24px;border:1px solid #333;font-family:Arial;">
    <div style="display:flex; justify-content:space-between; align-items:flex-start;">
        <div>
            <h2 style="margin:0;">COMMERCIAL INVOICE</h2>
            <div style="margin-top:6px; font-size:14px;">
                <div><b>Seller / Beneficiary:</b> {beneficiary}</div>
                <div><b>Buyer / Applicant:</b> {applicant}</div>
            </div>
        </div>
        <div style="text-align:right; font-size:14px;">
            <div><b>Invoice Date:</b> {issue_date}</div>
            <div><b>Currency:</b> {currency}</div>
            <div><b>Total Amount:</b> {amount}</div>
        </div>
    </div>
    <hr style="margin: 16px 0; border: none; border-top: 1px solid #999;" />
    <div style="font-size:14px;">
        <div style="margin-bottom:10px;"><b>Description of Goods:</b></div>
        <div style="white-space:pre-wrap; border:1px solid #ccc; padding:12px;">{desc}</div>
    </div>
    <div style="margin-top:20px; font-size:14px;">
        <div><b>Declaration:</b> We hereby certify the above goods are of the stated description and value.</div>
        <div style="margin-top:40px; display:flex; justify-content:space-between;">
            <div>_________________________<br/>Authorized Signature</div>
            <div style="text-align:right;">Stamp / Seal</div>
        </div>
    </div>
</div>
""")


def render_packing_list_html(packing: dict) -> str:
    """渲染装箱单HTML"""
    goods = safe_multiline(packing.get("goods") or packing.get("description") or "")
    exporter = safe_text(packing.get("exporter") or packing.get("shipper") or "")
    importer = safe_text(packing.get("importer") or packing.get("consignee") or "")
    packages = safe_text(packing.get("package_count") or "")
    gross = safe_text(packing.get("gross_weight", ""))
    net = safe_text(packing.get("net_weight", ""))
    marks = safe_text(packing.get("marks", ""))

    return html_block(f"""
<div style="width:800px;margin:auto;padding:24px;border:1px solid #333;font-family:Arial;">
    <h2 style="text-align:center;">PACKING LIST</h2>
    <div style="display:flex;justify-content:space-between;font-size:14px;">
        <div><b>Exporter:</b> {exporter}</div>
        <div><b>Importer:</b> {importer}</div>
    </div>
    <hr style="margin: 14px 0;"/>
    <div style="font-size:14px;">
        <p><b>Goods:</b></p>
        <div style="border:1px solid #ccc;padding:10px;white-space:pre-wrap;">{goods}</div>
        <div style="margin-top:12px;display:flex;gap:24px;flex-wrap:wrap;">
            <div><b>Packages:</b> {packages}</div>
            <div><b>Gross Weight:</b> {gross}</div>
            <div><b>Net Weight:</b> {net}</div>
            <div><b>Marks:</b> {marks}</div>
        </div>
    </div>
    <div style="margin-top:40px;text-align:right;font-size:14px;">
        _________________________<br/>Authorized Signature
    </div>
</div>
""")


def render_bill_of_lading_html(bl: dict) -> str:
    """渲染提单HTML"""
    shipper = safe_text(bl.get("shipper", ""))
    consignee = safe_text(bl.get("consignee", ""))
    pol = safe_text(bl.get("port_of_loading", ""))
    pod = safe_text(bl.get("port_of_discharge", ""))
    ship_date = safe_text(bl.get("shipment_date", ""))

    return html_block(f"""
<div style="width:800px;margin:auto;padding:24px;border:1px solid #333;font-family:Arial;">
    <h2 style="text-align:center;">BILL OF LADING</h2>
    <div style="font-size:14px;">
        <p><b>Shipper:</b> {shipper}</p>
        <p><b>Consignee:</b> {consignee}</p>
        <div style="display:flex;gap:24px;flex-wrap:wrap;">
            <div><b>Port of Loading:</b> {pol}</div>
            <div><b>Port of Discharge:</b> {pod}</div>
            <div><b>Shipment Date:</b> {ship_date}</div>
        </div>
    </div>
    <div style="margin-top:40px;text-align:right;font-size:14px;">
        _________________________<br/>Authorized Signature
    </div>
</div>
""")


def render_insurance_policy_html(policy: dict) -> str:
    """渲染保险单HTML"""
    insured_amount = safe_text(policy.get("insured_amount", ""))
    insured = safe_text(policy.get("insured", ""))
    currency = safe_text(policy.get("currency", ""))
    coverage = safe_text(policy.get("coverage", ""))
    claims = safe_text(policy.get("claims_payable_at", ""))
    issue_date = safe_text(policy.get("issue_date", ""))
    underwriter = safe_text(policy.get("underwriter", ""))

    return html_block(f"""
<div style="width:800px;margin:auto;padding:24px;border:1px solid #333;font-family:Arial;">
    <h2 style="text-align:center;">INSURANCE POLICY / CERTIFICATE</h2>
    <div style="font-size:14px;">
        <p><b>Insured:</b> {insured}</p>
        <p><b>Currency:</b> {currency}</p>
        <p><b>Insured Amount:</b> {insured_amount}</p>
        <p><b>Coverage:</b> {coverage}</p>
        <p><b>Claims Payable At:</b> {claims}</p>
        <p><b>Issue Date:</b> {issue_date}</p>
        <p><b>Underwriter:</b> {underwriter}</p>
    </div>
    <div style="margin-top:40px;text-align:right;font-size:14px;">
        _________________________<br/>Authorized Signature
    </div>
</div>
""")


def render_certificate_of_origin_html(cert: dict) -> str:
    """渲染原产地证HTML"""
    goods = safe_multiline(cert.get("goods") or "")
    exporter = safe_text(cert.get("exporter", ""))
    importer = safe_text(cert.get("importer", ""))
    origin_country = safe_text(cert.get("origin_country", ""))
    dest_country = safe_text(cert.get("destination_country", ""))
    issue_date = safe_text(cert.get("issue_date", ""))
    issuer = safe_text(cert.get("issuer", ""))

    return html_block(f"""
<div style="width:800px;margin:auto;padding:24px;border:1px solid #333;font-family:Arial;">
    <h2 style="text-align:center;">CERTIFICATE OF ORIGIN</h2>
    <div style="font-size:14px;">
        <p><b>Exporter:</b> {exporter}</p>
        <p><b>Importer:</b> {importer}</p>
        <p><b>Country of Origin:</b> {origin_country}</p>
        <p><b>Destination Country:</b> {dest_country}</p>
        <p><b>Issue Date:</b> {issue_date}</p>
        <p><b>Issuer:</b> {issuer}</p>
        <p><b>Goods:</b></p>
        <div style="border:1px solid #ccc;padding:10px;white-space:pre-wrap;">{goods}</div>
    </div>
    <div style="margin-top:40px;display:flex;justify-content:space-between;font-size:14px;">
        <div>Stamp / Seal</div>
        <div style="text-align:right;">_________________________<br/>Authorized Signature</div>
    </div>
</div>
""")


def render_draft_html(draft: dict) -> str:
    """渲染汇票HTML"""
    lc_no = safe_text(draft.get("lc_no", ""))
    drawer = safe_text(draft.get("drawer", ""))
    drawee = safe_text(draft.get("drawee", ""))
    tenor = safe_text(draft.get("tenor", ""))
    currency = safe_text(draft.get("currency", ""))
    amount = safe_text(draft.get("amount", ""))
    issue_date = safe_text(draft.get("issue_date", ""))

    return html_block(f"""
<div style="width:800px;margin:auto;padding:24px;border:1px solid #333;font-family:Arial;">
    <h2 style="text-align:center;">BILL OF EXCHANGE (DRAFT)</h2>
    <p><b>LC No:</b> {lc_no}</p>
    <p><b>Drawer:</b> {drawer}</p>
    <p><b>Drawee:</b> {drawee}</p>
    <p><b>Tenor:</b> {tenor}</p>
    <p><b>Amount:</b> {currency} {amount}</p>
    <p><b>Issue Date:</b> {issue_date}</p>
    <br/><br/>
    <p style="text-align:right;">_________________________<br/>Authorized Signature</p>
</div>
""")


def render_beneficiary_statement_html(stmt: dict) -> str:
    """渲染受益人声明HTML"""
    beneficiary = safe_text(stmt.get("beneficiary", ""))
    applicant = safe_text(stmt.get("applicant", ""))
    lc_no = safe_text(stmt.get("lc_no", ""))
    date = safe_text(stmt.get("date", ""))
    statement = safe_multiline(stmt.get("statement", ""))

    return html_block(f"""
<div style="width:800px;margin:auto;padding:24px;border:1px solid #333;font-family:Arial;">
    <h2 style="text-align:center;">BENEFICIARY STATEMENT</h2>
    <p><b>Beneficiary:</b> {beneficiary}</p>
    <p><b>Applicant:</b> {applicant}</p>
    <p><b>LC No:</b> {lc_no}</p>
    <p><b>Date:</b> {date}</p>
    <hr/>
    <p style="white-space:pre-wrap;">{statement}</p>
    <br/><br/>
    <p style="text-align:right;">_________________________<br/>Authorized Signature</p>
</div>
""")


def render_inspection_certificate_html(cert: dict) -> str:
    """渲染检验证书HTML"""
    lc_no = safe_text(cert.get("lc_no", ""))
    company = safe_text(cert.get("inspection_company", ""))
    date = safe_text(cert.get("inspection_date", ""))
    goods = safe_multiline(cert.get("goods", ""))
    result = safe_text(cert.get("result", ""))

    return html_block(f"""
<div style="width:800px;margin:auto;padding:24px;border:1px solid #333;font-family:Arial;">
    <h2 style="text-align:center;">INSPECTION CERTIFICATE</h2>
    <p><b>LC No:</b> {lc_no}</p>
    <p><b>Inspection Company:</b> {company}</p>
    <p><b>Inspection Date:</b> {date}</p>
    <p><b>Goods:</b></p>
    <div style="border:1px solid #ccc;padding:12px;white-space:pre-wrap;">{goods}</div>
    <p><b>Result:</b> {result}</p>
    <br/><br/>
    <p style="text-align:right;">_________________________<br/>Authorized Signature</p>
</div>
""")


def render_document_html(doc: dict) -> str:
    """根据单据类型渲染HTML"""
    doc_type = doc.get("type", "UNKNOWN")

    if doc_type == "INVOICE":
        return render_invoice_html(doc)
    elif doc_type == "PACKING_LIST":
        return render_packing_list_html(doc)
    elif doc_type == "BILL_OF_LADING":
        return render_bill_of_lading_html(doc)
    elif doc_type in ["INSURANCE_POLICY", "INSURANCE"]:
        return render_insurance_policy_html(doc)
    elif doc_type == "CERTIFICATE_OF_ORIGIN":
        return render_certificate_of_origin_html(doc)
    elif doc_type == "DRAFT":
        return render_draft_html(doc)
    elif doc_type == "BENEFICIARY_STATEMENT":
        return render_beneficiary_statement_html(doc)
    elif doc_type == "INSPECTION_CERTIFICATE":
        return render_inspection_certificate_html(doc)
    else:
        return f"<pre>{safe_text(str(doc))}</pre>"


# ==================== 辅助函数 ====================

def generate_mock_lc():
    """生成模拟信用证"""
    return {
        "20": "LCREF123",
        "31C": "20240101",
        "31D": "20240630SHANGHAI",
        "32B": "USD500000",
        "45A": "MACHINERY PARTS",
        "46A": "INVOICE BL PACKING LIST",
        "50": "IMPORTER COMPANY",
        "59": "EXPORTER COMPANY"
    }


# ==================== 命令行主函数 ====================

def main_cli():
    """命令行版本主函数"""
    ui = ConsoleUI()
    ui.show_welcome()

    print("\n请粘贴SWIFT信用证原文（每行回车，输入END结束）：")
    lines = []
    while True:
        line = input()
        if line.strip() == "END":
            break
        lines.append(line)

    swift_text = "\n".join(lines)
    if not swift_text.strip():
        print("你没有输入任何内容，程序结束。")
        return

    # 解析信用证
    parser = SwiftLCParser()
    lc_fields = parser.parse(swift_text)
    print(f"\n解析成功！信用证类型: {lc_fields.get('MESSAGE_TYPE', 'MT700')}")

    # 手动补录
    lc_fields = ui.manual_fill_missing_fields(lc_fields)
    extra_fields = ui.input_extra_fields()
    ctx = {**lc_fields, **extra_fields}

    # 生成单据
    router = DocumentRouter()
    documents = router.generate_all(ctx)

    print("\n生成的单据类型：")
    for d in documents:
        print("-", d["type"])

    # 复核
    review_engine = ReviewEngine()
    review_result = review_engine.review(lc_fields, documents, [])

    print(f"\n复核结果 - 风险评分: {review_result['risk']['score']} - {review_result['risk']['risk_level']}")
    if review_result['issues']:
        print("发现不符点：")
        for issue in review_result['issues']:
            print(f"  - {issue.get('message', str(issue))}")
    else:
        print("未发现不符点，单据合格！")

    # 生成报告
    final_report = FinalReport()
    final_report.generate(review_result)

    ui.show_finish()


# ==================== Streamlit Web界面 ====================

def run_streamlit():
    """Streamlit Web界面入口"""
    try:
        import streamlit as st
        import pandas as pd
    except ImportError:
        print("请先安装streamlit和pandas: pip install streamlit pandas")
        return

    # 初始化session state
    if 'lc_fields' not in st.session_state:
        st.session_state.lc_fields = None
    if 'documents' not in st.session_state:
        st.session_state.documents = None
    if 'review_result' not in st.session_state:
        st.session_state.review_result = None
    if 'existing_docs' not in st.session_state:
        st.session_state.existing_docs = []
    if 'step' not in st.session_state:
        st.session_state.step = 1

    def is_blank(v):
        """检查是否为空"""
        return not str(v or "").strip()

    def show_html_auto_height(html_str: str, min_h: int = 260, max_h: int = 900, px_per_line: int = 18):
        """HTML自动高度显示"""
        lines = len(html_str.splitlines())
        h = max(min_h, min(max_h, lines * px_per_line))
        st.components.v1.html(html_str, height=h, scrolling=False)

    st.set_page_config(page_title="SWIFT信用证AI制单系统", layout="wide")
    st.title("📄 SWIFT信用证AI制单系统")
    st.markdown("---")

    # 侧边栏 - 步骤导航
    with st.sidebar:
        st.header("系统步骤")
        steps = {
            1: "1️⃣ 扫描信用证",
            2: "2️⃣ 自动生成单据",
            3: "3️⃣ 补录与修改",
            4: "4️⃣ AI复核比对",
            5: "5️⃣ 导出结果"
        }

        for step_num, step_name in steps.items():
            if st.session_state.step == step_num:
                st.markdown(f"**👉 {step_name}**")
            else:
                st.markdown(step_name)

        st.markdown("---")

        # 功能按钮
        if st.button("🔄 重置系统"):
            st.session_state.lc_fields = None
            st.session_state.documents = None
            st.session_state.review_result = None
            st.session_state.existing_docs = []
            st.session_state.step = 1
            st.rerun()

    # ==================== 第一步：扫描信用证 ====================
    if st.session_state.step == 1:
        st.header("第一步：扫描信用证")

        col1, col2 = st.columns([1, 1])

        with col1:
            st.subheader("📋 输入SWIFT信用证原文")
            st.info("请粘贴MT700/MT707格式的信用证文本")

            swift_text = st.text_area(
                "信用证原文",
                height=300,
                placeholder=":20:LC123456\n:31C:20240101\n:31D:20240630CHINA\n:32B:USD500000\n..."
            )

            uploaded_file = st.file_uploader("或者上传文本文件", type=['txt'])
            if uploaded_file:
                swift_text = uploaded_file.read().decode('utf-8')

            if st.button("🔍 解析信用证", type="primary"):
                if not swift_text.strip():
                    st.error("请输入信用证内容")
                else:
                    with st.spinner("正在解析..."):
                        try:
                            parser = SwiftLCParser()
                            st.session_state.lc_fields = parser.parse(swift_text)

                            # 检测消息类型
                            msg_type = st.session_state.lc_fields.get("MESSAGE_TYPE", "MT700")
                            st.success(f"解析成功！信用证类型: {msg_type}")

                            # 进入第二步
                            st.session_state.step = 2
                            st.rerun()
                        except Exception as e:
                            st.error(f"解析失败: {str(e)}")

        with col2:
            st.subheader("📚 使用示例")
            st.info("点击下方按钮使用示例信用证")

            if st.button("📝 加载示例信用证 (MT700)"):
                example_lc = """:20:LC2024001
:27:1/1
:31C:20240115
:31D:20240715CHINA
:32B:USD150000
:40A:IRREVOCABLE
:41A:ANY BANK BY NEGOTIATION
:42C:AT SIGHT
:43P:ALLOWED
:43T:ALLOWED
:44A:SHANGHAI
:44B:NEW YORK
:44C:20240630
:45A:MACHINERY AND EQUIPMENT
CIF NEW YORK
:46A:+SIGNED COMMERCIAL INVOICE IN 3 COPIES
+FULL SET OF CLEAN ON BOARD BILL OF LADING
+PACKING LIST IN 3 COPIES
+CERTIFICATE OF ORIGIN
+INSURANCE POLICY
:47A:+ALL DOCUMENTS MUST BE ISSUED IN ENGLISH
+THIRD PARTY DOCUMENTS ACCEPTABLE
:49:WITHOUT
:50:IMPORT COMPANY INC, NEW YORK, USA
:59:EXPORT COMPANY LTD, SHANGHAI, CHINA
:71B:ALL BANK CHARGES OUTSIDE ISSUING BANK ARE FOR BENEFICIARY"""
                parser = SwiftLCParser()
                st.session_state.lc_fields = parser.parse(example_lc)
                st.session_state.step = 2
                st.rerun()

            st.subheader("📊 字段说明")
            st.caption("根据《外贸制单实务》P.38-39")

            # 显示字段说明表格
            field_df = pd.DataFrame([
                {"域名": "20", "含义": "跟单信用证号码", "必选": "✅"},
                {"域名": "31C", "含义": "开证日期", "必选": "✅"},
                {"域名": "31D", "含义": "有效期和有效地点", "必选": "✅"},
                {"域名": "32B", "含义": "货币代码、金额", "必选": "✅"},
                {"域名": "40A", "含义": "跟单信用证形式", "必选": "✅"},
                {"域名": "41A/D", "含义": "指定的有关银行及信用证支付的方式", "必选": "✅"},
                {"域名": "42C", "含义": "汇票付款日期", "必选": "❌"},
                {"域名": "43P", "含义": "分装条款", "必选": "❌"},
                {"域名": "44C", "含义": "最迟装运日期", "必选": "❌"},
                {"域名": "45A", "含义": "货物/劳务描述", "必选": "❌"},
                {"域名": "46A", "含义": "单据要求", "必选": "❌"},
                {"域名": "49", "含义": "保兑指示", "必选": "✅"},
                {"域名": "50", "含义": "开证申请人", "必选": "✅"},
                {"域名": "59", "含义": "受益人", "必选": "✅"},
            ])
            st.dataframe(field_df, hide_index=True, use_container_width=True)

    # ==================== 第二步：自动生成单据 ====================
    elif st.session_state.step == 2:
        st.header("第二步：自动生成全套议付单据")

        if st.session_state.lc_fields is None:
            st.error("请先解析信用证")
            if st.button("返回第一步"):
                st.session_state.step = 1
                st.rerun()
        else:
            col1, col2 = st.columns([1, 2])

            with col1:
                st.subheader("📄 解析的信用证字段")

                # 显示解析结果
                lc_data = []
                for tag in ["20", "31C", "31D", "32B", "45A", "46A", "47A", "50", "59"]:
                    if tag in st.session_state.lc_fields and st.session_state.lc_fields[tag]:
                        lc_data.append({
                            "字段": tag,
                            "值": st.session_state.lc_fields[tag][:100] + (
                                "..." if len(st.session_state.lc_fields[tag]) > 100 else "")
                        })

                if lc_data:
                    st.dataframe(pd.DataFrame(lc_data), hide_index=True, use_container_width=True)
                else:
                    st.warning("未解析到任何字段")

                if st.button("⚙️ 生成单据", type="primary"):
                    with st.spinner("正在生成全套单据..."):
                        router = DocumentRouter()
                        ctx = st.session_state.lc_fields.copy()
                        st.session_state.documents = router.generate_all(ctx)

                        st.success(f"成功生成 {len(st.session_state.documents)} 份单据")

            with col2:
                if st.session_state.documents:
                    st.subheader("📑 生成的单据列表")

                    # 显示单据类型
                    doc_types = [d.get("type", "UNKNOWN") for d in st.session_state.documents]
                    doc_df = pd.DataFrame({
                        "序号": range(1, len(doc_types) + 1),
                        "单据类型": doc_types
                    })
                    st.dataframe(doc_df, hide_index=True, use_container_width=True)

                    col_next1, col_next2 = st.columns(2)
                    with col_next1:
                        if st.button("➡️ 进入补录与修改"):
                            st.session_state.step = 3
                            st.rerun()
                else:
                    st.info("点击左侧的「生成单据」按钮生成全套单据")

                    # 显示可生成的单据类型
                    st.subheader("📋 系统可生成的单据")
                    st.markdown("""
                    - ✅ 商业发票 (Commercial Invoice)
                    - ✅ 装箱单 (Packing List)
                    - ✅ 提单 (Bill of Lading)
                    - ✅ 保险单 (Insurance Policy)
                    - ✅ 原产地证 (Certificate of Origin)
                    - ✅ 汇票 (Draft)
                    - ✅ 受益人声明 (Beneficiary Statement)
                    - ✅ 检验证书 (Inspection Certificate)
                    """)

    # ==================== 第三步：补录与修改 ====================
    elif st.session_state.step == 3:
        st.header("第三步：补录与修改")

        if st.session_state.documents is None:
            st.error("请先生成单据")
            if st.button("返回第二步"):
                st.session_state.step = 2
                st.rerun()
        else:
            st.info("根据信用证要求，补充或修改单据内容")

            tab1, tab2 = st.tabs(["📝 信用证补录", "📑 单据修改"])

            with tab1:
                st.subheader("信用证字段补录")

                # 获取字段定义
                msg_type = st.session_state.lc_fields.get("MESSAGE_TYPE", "MT700")
                field_defs_local = get_field_defs(msg_type)

                # 创建补录表单
                with st.form("lc_fill_form"):
                    updated_fields = {}

                    # 必选字段
                    st.markdown("**必选字段**")
                    required_fields = [f for f in field_defs_local if f["required"]]
                    for field in required_fields:
                        tag = field["tag"]
                        current = st.session_state.lc_fields.get(tag, "")
                        updated_fields[tag] = st.text_input(
                            f"{tag} - {field['name']}",
                            value=current if current else "",
                            key=f"fill_{tag}"
                        )

                    st.markdown("---")
                    st.markdown("**可选字段**")
                    optional_fields = [f for f in field_defs_local if not f["required"]]
                    for field in optional_fields[:10]:  # 限制显示数量
                        tag = field["tag"]
                        current = st.session_state.lc_fields.get(tag, "")
                        updated_fields[tag] = st.text_input(
                            f"{tag} - {field['name']} (可选)",
                            value=current if current else "",
                            key=f"fill_{tag}_opt"
                        )

                    st.markdown("---")
                    st.markdown("**补充信息**")
                    extra_drawee = st.text_input("汇票-受票人 (Drawee)",
                                                 value=st.session_state.lc_fields.get("drawee", ""))
                    extra_tenor = st.text_input("汇票-付款期限 (Tenor)",
                                                value=st.session_state.lc_fields.get("tenor", ""))
                    extra_inspection = st.text_input("检验机构",
                                                     value=st.session_state.lc_fields.get("inspection_company", ""))

                    submitted = st.form_submit_button("💾 保存补录", type="primary")

                    if submitted:
                        # 更新字段
                        for tag, value in updated_fields.items():
                            if value:
                                st.session_state.lc_fields[tag] = value

                        # 更新补充信息
                        if extra_drawee:
                            st.session_state.lc_fields["drawee"] = extra_drawee
                        if extra_tenor:
                            st.session_state.lc_fields["tenor"] = extra_tenor
                        if extra_inspection:
                            st.session_state.lc_fields["inspection_company"] = extra_inspection

                        st.success("补录信息已保存")

            with tab2:
                st.subheader("单据内容修改")

                # 选择要修改的单据
                doc_options = [f"{i + 1}. {d.get('type', 'UNKNOWN')}" for i, d in enumerate(st.session_state.documents)]
                if doc_options:
                    selected_idx = st.selectbox("选择要修改的单据", range(len(doc_options)),
                                                format_func=lambda x: doc_options[x])

                    if selected_idx is not None:
                        doc = st.session_state.documents[selected_idx]
                        doc_type = doc.get("type", "UNKNOWN")

                        st.markdown(f"**修改 {doc_type}**")

                        with st.form(f"edit_doc_{selected_idx}"):
                            updated_doc = doc.copy()

                            if doc_type == "INVOICE":
                                updated_doc["beneficiary"] = st.text_input("受益人", doc.get("beneficiary", ""))
                                updated_doc["applicant"] = st.text_input("申请人", doc.get("applicant", ""))
                                updated_doc["amount"] = st.number_input("金额", value=float(doc.get("amount", 0)))
                                updated_doc["description"] = st.text_area("货物描述", doc.get("description", ""),
                                                                          height=100)

                            elif doc_type == "PACKING_LIST":
                                updated_doc["exporter"] = st.text_input("出口商", doc.get("exporter", ""))
                                updated_doc["importer"] = st.text_input("进口商", doc.get("importer", ""))
                                updated_doc["package_count"] = st.number_input("包装数量",
                                                                               value=int(doc.get("package_count", 100)))
                                updated_doc["gross_weight"] = st.text_input("毛重", doc.get("gross_weight", ""))

                            elif doc_type == "BILL_OF_LADING":
                                updated_doc["shipper"] = st.text_input("托运人", doc.get("shipper", ""))
                                updated_doc["consignee"] = st.text_input("收货人", doc.get("consignee", ""))
                                updated_doc["port_of_loading"] = st.text_input("装运港", doc.get("port_of_loading", ""))
                                updated_doc["port_of_discharge"] = st.text_input("卸货港",
                                                                                 doc.get("port_of_discharge", ""))

                            else:
                                # 通用编辑
                                for key, value in doc.items():
                                    if key not in ["type"]:
                                        updated_doc[key] = st.text_input(f"{key}", str(value))

                            submitted = st.form_submit_button("💾 保存修改")
                            if submitted:
                                st.session_state.documents[selected_idx] = updated_doc
                                st.success("修改已保存")

            col1, col2, col3 = st.columns(3)
            with col2:
                if st.button("➡️ 进入AI复核比对", type="primary"):
                    st.session_state.step = 4
                    st.rerun()

    # ==================== 第四步：AI复核比对 ====================
    elif st.session_state.step == 4:
        st.header("第四步：AI复核与比对")

        if st.session_state.documents is None:
            st.error("请先生成单据")
            if st.button("返回第二步"):
                st.session_state.step = 2
                st.rerun()
        else:
            st.subheader("🤖 AI复核结果")

            # 是否上传已有单据进行比对
            with st.expander("📤 上传您已填写的单据进行比对"):
                st.info("如果您已经填写了部分单据，可以上传进行比对")

                doc_types = ["INVOICE", "PACKING_LIST", "BILL_OF_LADING", "INSURANCE_POLICY",
                             "CERTIFICATE_OF_ORIGIN", "DRAFT", "BENEFICIARY_STATEMENT", "INSPECTION_CERTIFICATE"]
                selected_type = st.selectbox("选择单据类型", doc_types)

                uploaded_file = st.file_uploader("上传单据文件 (JSON/TXT)", type=['json', 'txt'])

                if uploaded_file and st.button("比对"):
                    try:
                        content = uploaded_file.read().decode('utf-8')
                        import json
                        existing_doc = json.loads(content)
                        existing_doc["type"] = selected_type
                        st.session_state.existing_docs.append(existing_doc)
                        st.success("已添加比对单据")
                    except Exception as e:
                        st.error(f"解析失败: {str(e)}")

            # 执行复核
            if st.button("🔍 执行AI复核", type="primary"):
                with st.spinner("正在复核..."):
                    review_engine = ReviewEngine()
                    st.session_state.review_result = review_engine.review(
                        st.session_state.lc_fields,
                        st.session_state.documents,
                        st.session_state.existing_docs
                    )

            # 显示复核结果
            if st.session_state.review_result:
                result = st.session_state.review_result

                # 风险评分
                risk = result['risk']
                score = risk['score']
                level = risk['risk_level']

                col1, col2, col3 = st.columns(3)
                with col1:
                    st.metric("风险评分", f"{score}")
                with col2:
                    if level == "LOW":
                        st.metric("风险等级", "低风险", delta="✅")
                    elif level == "MEDIUM":
                        st.metric("风险等级", "中风险", delta="⚠️")
                    else:
                        st.metric("风险等级", "高风险", delta="❌")
                with col3:
                    st.metric("不符点数量", len(result['issues']))

                # 进度条
                st.progress(score / 100, text=f"合规度: {score}%")

                # 不符点列表
                if result['issues']:
                    st.subheader("❌ 发现的不符点")
                    issues_df = pd.DataFrame([
                        {
                            "类型": issue.get('type', 'UNKNOWN'),
                            "描述": issue.get('message', str(issue))
                        } for issue in result['issues']
                    ])
                    st.dataframe(issues_df, use_container_width=True, hide_index=True)
                else:
                    st.success("✅ 未发现不符点，所有单据合格！")

                # 比对结果
                if result['comparisons']:
                    st.subheader("🔄 与已上传单据的比对结果")
                    for comp in result['comparisons']:
                        with st.expander(f"{comp['type']} - {len(comp['differences'])} 处差异"):
                            diff_df = pd.DataFrame(comp['differences'])
                            st.dataframe(diff_df, use_container_width=True)

                # 继续按钮
                if st.button("➡️ 进入导出结果"):
                    st.session_state.step = 5
                    st.rerun()

    # ==================== 第五步：导出结果 ====================
    elif st.session_state.step == 5:
        st.header("第五步：导出结果")

        if st.session_state.documents:
            st.subheader("📊 单据预览")

            # 选择要预览的单据
            doc_options = [f"{i + 1}. {d.get('type', 'UNKNOWN')}" for i, d in enumerate(st.session_state.documents)]
            if doc_options:
                selected_idx = st.selectbox("选择预览的单据", range(len(doc_options)),
                                            format_func=lambda x: doc_options[x])

                if selected_idx is not None:
                    doc = st.session_state.documents[selected_idx]

                    # 渲染HTML
                    html_content = render_document_html(doc)
                    show_html_auto_height(html_content)

            # 导出选项
            st.subheader("💾 导出选项")

            col1, col2, col3, col4 = st.columns(4)

            with col1:
                if st.button("📥 导出所有单据 (JSON)"):
                    import json
                    export_data = {
                        "lc_fields": st.session_state.lc_fields,
                        "documents": st.session_state.documents,
                        "review_result": st.session_state.review_result,
                        "timestamp": datetime.datetime.now().isoformat()
                    }

                    st.download_button(
                        label="下载JSON文件",
                        data=json.dumps(export_data, ensure_ascii=False, indent=2, default=str),
                        file_name=f"lc_documents_{datetime.datetime.now().strftime('%Y%m%d_%H%M%S')}.json",
                        mime="application/json"
                    )

            with col2:
                if st.button("📄 导出不符点报告"):
                    if st.session_state.review_result:
                        report_lines = ["不符点报告", "=" * 50]
                        if st.session_state.review_result.get('issues'):
                            for issue in st.session_state.review_result['issues']:
                                report_lines.append(f"- {issue.get('message', str(issue))}")
                        else:
                            report_lines.append("未发现不符点")

                        st.download_button(
                            label="下载报告",
                            data="\n".join(report_lines),
                            file_name=f"discrepancy_report_{datetime.datetime.now().strftime('%Y%m%d_%H%M%S')}.txt",
                            mime="text/plain"
                        )

            with col3:
                if st.button("🔄 重新制单"):
                    st.session_state.step = 2
                    st.rerun()

            with col4:
                if st.button("🏁 完成并退出"):
                    st.balloons()
                    st.success("制单完成！感谢使用")
                    st.session_state.step = 1

            # 最终结果
            if st.session_state.review_result:
                st.subheader("📋 最终审核结论")
                risk = st.session_state.review_result['risk']

                if risk['score'] >= 90:
                    st.success(f"✅ 审核通过！风险评分: {risk['score']} - {risk['risk_level']}")
                elif risk['score'] >= 70:
                    st.warning(f"⚠️ 审核基本通过，建议检查不符点。风险评分: {risk['score']} - {risk['risk_level']}")
                else:
                    st.error(f"❌ 审核不通过，请修改单据。风险评分: {risk['score']} - {risk['risk_level']}")
        else:
            st.error("没有可导出的单据")
            if st.button("返回第一步"):
                st.session_state.step = 1
                st.rerun()

    # 页脚
    st.markdown("---")
    st.caption("SWIFT信用证AI制单系统 v1.0 | 基于《外贸制单实务》开发")


# ==================== 主入口 ====================

if __name__ == "__main__":
    # 检查是否以streamlit方式运行
    if len(sys.argv) > 1 and sys.argv[1] == "streamlit":
        run_streamlit()
    else:
        # 命令行模式
        print("SWIFT信用证AI制单系统")
        print("=" * 40)
        print("1. 命令行模式 (直接运行)")
        print("2. Web界面模式 (streamlit)")
        print("=" * 40)

        choice = input("请选择运行模式 (1/2，默认1): ").strip()

        if choice == "2":
            print("\n正在启动Web界面...")
            print("请运行: streamlit run 信用证制单系统.py")
            print("或者直接执行: python 信用证制单系统.py streamlit")
        else:
            main_cli()