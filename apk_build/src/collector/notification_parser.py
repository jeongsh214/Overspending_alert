import re
from datetime import datetime, timedelta, timezone

KST = timezone(timedelta(hours=9))

# 신뢰할 수 있는 금융·결제·카드·은행·공식 전달(SMS/카톡/Gmail) 패키지 허용 목록
FINANCE_PACKAGES = {
    # 간편결제
    "com.kakaopay.app": ("카카오페이", "간편결제", "pay_app"),
    "viva.republica.toss": ("토스", "간편결제", "pay_app"),
    "com.naverfin.payapp": ("네이버페이", "간편결제", "pay_app"),
    "com.nhn.android.search": ("네이버페이", "간편결제", "pay_app"),
    "com.samsung.android.spay": ("삼성페이", "간편결제", "pay_app"),
    "com.samsung.android.spaymini": ("삼성페이", "간편결제", "pay_app"),
    "com.samsung.android.samsungwallet": ("삼성월렛", "간편결제", "pay_app"),
    "com.nhnent.payapp": ("페이코", "간편결제", "pay_app"),
    # 카드사 앱
    "com.shcard.smartpay": ("신한SOL페이", "신용카드 일시불", "card_bank"),
    "com.kbcard.cxh.appcard": ("KB Pay", "신용카드 일시불", "card_bank"),
    "com.kbcard.kbkookmincard": ("KB국민카드", "신용카드 일시불", "card_bank"),
    "com.hyundaicard.appcard": ("현대카드", "신용카드 일시불", "card_bank"),
    "kr.co.samsungcard.mpocket": ("삼성카드", "신용카드 일시불", "card_bank"),
    "com.lcacApp": ("롯데카드", "신용카드 일시불", "card_bank"),
    "com.hanaskcard.paycla": ("하나페이", "신용카드 일시불", "card_bank"),
    "com.hanaskcard.rocomo.potal": ("하나카드", "신용카드 일시불", "card_bank"),
    "com.wooricard.smartapp": ("우리카드", "신용카드 일시불", "card_bank"),
    "nh.smart.card": ("NH농협카드", "신용카드 일시불", "card_bank"),
    "com.bccard.android": ("페이북", "신용카드 일시불", "card_bank"),
    "kr.co.citibank.citimobile": ("씨티카드", "신용카드 일시불", "card_bank"),
    "com.citibank.cardapp": ("씨티카드", "신용카드 일시불", "card_bank"),
    # 은행 앱 (구·신 하나원큐, 전북은행, 케이뱅크, 카카오뱅크 등 포함)
    "com.kakaobank.channel": ("카카오뱅크", "체크카드", "card_bank"),
    "com.kbankwith.smartbank": ("케이뱅크", "체크카드", "card_bank"),
    "com.shinhan.sbanking": ("신한은행", "체크카드", "card_bank"),
    "com.shinhan.smartcaremgr": ("신한SOL뱅크", "체크카드", "card_bank"),
    "com.kbstar.kbbank": ("KB국민은행", "체크카드", "card_bank"),
    "com.wooribank.smart.npib": ("우리WON뱅킹", "체크카드", "card_bank"),
    "com.ibk.android.ionebank": ("IBK기업은행", "체크카드", "card_bank"),
    "nh.smart.banking": ("NH스마트뱅킹", "체크카드", "card_bank"),
    "com.nh.mobilenoti": ("NH스마트알림", "체크카드", "card_bank"),
    "com.hanabank.ebk.channel.android.hananbank": ("하나원큐", "체크카드", "card_bank"),
    "com.hanabank.ebk.channel.android.hanabank": ("하나원큐", "체크카드", "card_bank"),
    "com.hanabank.ebk.channel.android.oneq": ("하나원큐", "체크카드", "card_bank"),
    "com.hanabank.ebk.channel.android.hana1q": ("하나원큐", "체크카드", "card_bank"),
    "com.hanabank.ebk.channel.android.hanaoneq": ("하나원큐", "체크카드", "card_bank"),
    "com.hanabank.ebk.channel.android.n1q": ("하나원큐", "체크카드", "card_bank"),
    "com.hanabank.ebk.channel.android.cpb": ("하나원큐", "체크카드", "card_bank"),
    "com.kebhana.hanapush": ("하나은행알림", "체크카드", "card_bank"),
    "com.kebhana.hanabank": ("하나원큐", "체크카드", "card_bank"),
    "com.kebhana.oneq": ("하나원큐", "체크카드", "card_bank"),
    "com.kebhana.oneqbank": ("하나원큐", "체크카드", "card_bank"),
    "com.kebhana.hana1q": ("하나원큐", "체크카드", "card_bank"),
    "com.kebhana.hanaoneq": ("하나원큐", "체크카드", "card_bank"),
    "com.kebhana.ebk.channel.android.hananbank": ("하나원큐", "체크카드", "card_bank"),
    "com.kebhana.ebk.channel.android.oneq": ("하나원큐", "체크카드", "card_bank"),
    "com.kebhana.m.oneq": ("하나원큐", "체크카드", "card_bank"),
    "com.kebhana.newoneq": ("하나원큐", "체크카드", "card_bank"),
    "com.hanabank.oneq": ("하나원큐", "체크카드", "card_bank"),
    "com.hanabank.oneqbank": ("하나원큐", "체크카드", "card_bank"),
    "com.hanabank.hana1q": ("하나원큐", "체크카드", "card_bank"),
    "com.hanabank.hanaoneq": ("하나원큐", "체크카드", "card_bank"),
    "com.hanabank.newoneq": ("하나원큐", "체크카드", "card_bank"),
    "com.hanabank.n1q": ("하나원큐", "체크카드", "card_bank"),
    "com.hanabank.smartbank": ("하나원큐", "체크카드", "card_bank"),
    "com.hanafn.oneq": ("하나원큐", "체크카드", "card_bank"),
    "com.hanafn.hana1q": ("하나원큐", "체크카드", "card_bank"),
    "com.hanafn.hanaoneq": ("하나원큐", "체크카드", "card_bank"),
    "com.hanafn.hanabank.oneq": ("하나원큐", "체크카드", "card_bank"),
    "kr.co.hanabank.oneq": ("하나원큐", "체크카드", "card_bank"),
    "kr.co.kebhana.oneq": ("하나원큐", "체크카드", "card_bank"),
    "com.hana.ebiz.mbanking": ("하나은행", "체크카드", "card_bank"),
    "kr.co.jbbank.smartbank": ("전북은행", "체크카드", "card_bank"),
    "com.jbbank.smartbank": ("전북은행", "체크카드", "card_bank"),
    "com.jb.jbcard": ("JB카드", "신용카드 일시불", "card_bank"),
    "com.scbank.ma30": ("SC제일은행", "체크카드", "card_bank"),
    "com.epost.psf.sdsi": ("우체국금융", "체크카드", "card_bank"),
    # 2026-12-11 추가: 지방·특수·상호금융·저축은행 앱 (패키지 이름은 appgoblin.info·appbrain.com 앱 페이지에서 확인)
    "com.nonghyup.nhallonebank": ("NH올원뱅크", "체크카드", "card_bank"),
    "com.suhyup.psmb": ("수협은행", "체크카드", "card_bank"),
    "kr.co.busanbank.mbp": ("부산은행", "체크카드", "card_bank"),
    "com.knb.psb": ("경남은행", "체크카드", "card_bank"),
    "kr.co.dgb.dgbm": ("iM뱅크", "체크카드", "card_bank"),
    "com.kjbank.asb.pbanking": ("광주은행", "체크카드", "card_bank"),
    "com.jejubank.smartnew": ("제주은행", "체크카드", "card_bank"),
    "kr.co.jbbank.privatebank": ("전북은행", "체크카드", "card_bank"),
    "co.kr.kdb.android.smartkdb": ("KDB산업은행", "체크카드", "card_bank"),
    "com.smg.spbs": ("새마을금고", "체크카드", "card_bank"),
    "kr.co.kfcc.mobilebank": ("새마을금고", "체크카드", "card_bank"),
    "kr.co.cu.onbank": ("신협", "체크카드", "card_bank"),
    "com.sbi.saidabank": ("SBI저축은행", "체크카드", "card_bank"),
    "kr.co.nhsavingsbank.m": ("NH저축은행", "체크카드", "card_bank"),
    # 공식 전달 채널 (문자·카카오톡 알림톡·Gmail)
    "com.kakao.talk": ("카카오톡", "간편결제", "chat_or_pay"),
    "com.google.android.apps.messaging": ("문자", "모름", "sms"),
    "com.samsung.android.messaging": ("문자", "모름", "sms"),
    "com.android.mms": ("문자", "모름", "sms"),
    "com.google.android.gm": ("Gmail", "모름", "email"),
}

OFFICIAL_BANK_NAMESPACE_PREFIXES = (
    ("com.hanabank.", ("하나원큐", "체크카드", "card_bank")),
    ("com.kebhana.", ("하나원큐", "체크카드", "card_bank")),
    ("kr.co.hanabank.", ("하나원큐", "체크카드", "card_bank")),
    ("kr.co.kebhana.", ("하나원큐", "체크카드", "card_bank")),
    ("com.hanafn.", ("하나원큐", "체크카드", "card_bank")),
)
OFFICIAL_BANK_NAMESPACE_TOKENS = (
    "oneq", "1q", "hananbank", "hanabank", "hanapush", "smartbank", "mbanking", "bank", "push", "alimi", "alert", "pay",
)

TRUSTED_FINANCE_ISSUER_KEYWORDS = (
    "신한카드", "신한은행", "신한체크", "신한sol", "국민카드", "kb국민", "kbpay", "kb pay",
    "현대카드", "삼성카드", "삼성페이", "삼성월렛", "롯데카드", "하나카드", "하나은행", "하나원큐", "하나페이",
    "우리카드", "우리은행", "농협카드", "nh농협", "nh카드", "기업은행", "ibk", "비씨카드", "bc카드", "페이북",
    "씨티카드", "전북은행", "jb카드", "광주은행", "부산은행", "대구은행", "제주은행", "수협카드", "우체국",
    "카카오페이", "카카오뱅크", "토스뱅크", "토스페이", "토스페이먼츠", "네이버페이", "페이코", "케이뱅크",
    "체크카드", "신용카드",
)

# 전국 은행 이름 사전: 은행 문자(출금·이체)를 알아보는 데 쓴다.
# 시중·인터넷·지방·특수은행, 상호금융(농협·수협·신협·새마을금고·산림조합), 우체국, 저축은행을 모두 넣었다.
BANK_NAME_WORDS = (
    "농협", "nh", "수협", "sh수협", "신한", "국민", "kb", "우리", "하나", "기업", "ibk",
    "sc제일", "제일은행", "씨티", "citi", "부산", "bnk", "경남", "대구", "im뱅크", "dgb",
    "광주", "전북", "jb", "제주", "산업은행", "kdb", "수출입", "우체국", "새마을", "mg",
    "신협", "산림조합", "저축은행", "카카오뱅크", "케이뱅크", "토스뱅크", "토스",
)
# 짧은 영문(nh, kb, mg, jb …)은 다른 영어 낱말 속에 섞여 걸리지 않게 앞뒤가 영문자가 아닐 때만 인정한다.
BANK_NAME_RE = re.compile(
    "|".join(
        (rf"(?<![a-z]){re.escape(w)}(?![a-z])" if w.isascii() else re.escape(w))
        for w in sorted(BANK_NAME_WORDS, key=len, reverse=True)
    ),
    re.IGNORECASE,
)
# 은행 문자 안의 링크·전화 유도는 사칭(스미싱)일 수 있어 이체 확인에서 뺀다.
SMS_LINK_RE = re.compile(r"https?://|www\.|bit\.ly|[a-z0-9-]+\.(?:kr|com|net|me|ly)/", re.IGNORECASE)


# 은행 문자 발신자로 볼 수 있는 표시: 대표번호 같은 숫자, 또는 '농협'·'NH농협'처럼 은행 이름이 든 저장 이름
SMS_SENDER_OK_RE = re.compile(r"^\s*[0-9\-\s()+#]{4,}\s*$|" + BANK_NAME_RE.pattern, re.IGNORECASE)
WEB_SENDER_RE = re.compile(r"web\s*발신", re.IGNORECASE)


def _is_bank_sms(title: str, full_text: str) -> bool:
    """문자 앱으로 온 알림이 '은행이 보낸 입출금 문자'로 보이면 True."""
    digits = re.sub(r"[^0-9]", "", title or "")
    if digits.startswith("010") and len(digits) >= 10:
        return False  # 개인 휴대폰 번호 발신은 은행 문자가 아님
    if SMS_LINK_RE.search(full_text):
        return False  # 링크가 붙은 문자는 사칭 가능성
    if not (SMS_SENDER_OK_RE.search(title or "") or WEB_SENDER_RE.search(full_text)):
        return False  # '김철수'처럼 사람 이름으로 온 문자는 대화로 본다
    return bool(BANK_NAME_RE.search(full_text))


OFFICIAL_KAKAOTALK_EXACT_TITLES = {
    "카카오페이", "카카오뱅크", "카카오페이증권", "카카오톡", "카카오",
    "토스", "토스뱅크", "토스페이", "토스페이먼츠", "네이버페이",
    "kg이니시스", "nhn kcp", "나이스페이", "나이스페이먼츠", "다날",
    "신한카드", "신한은행", "신한sol페이", "kb국민카드", "kb국민은행", "kb pay", "kbpay",
    "현대카드", "삼성카드", "롯데카드", "하나카드", "하나은행", "하나원큐", "하나페이",
    "우리카드", "우리은행", "nh농협카드", "농협카드", "ibk기업은행", "기업은행", "페이북", "비씨카드",
    "전북은행", "씨티카드", "케이뱅크", "쿠팡", "배달의민족", "요기요", "올리브영", "티몬", "위메프",
    "알림톡", "카카오페이 알림톡",
}

CHAT_STYLE_PATTERNS = (
    "?", "ㅋㅋ", "ㅎㅎ", "ㅠㅠ", "ㅜㅜ", "줄게", "먹자", "할까", "보낼게", "줘", "사줘", "같이", "나중에",
)

SMISHING_PATTERNS = (
    r"\[(?:국제|국외)발신\][^\n]*(?:승인|결제|기프트카드|본인\s*사용|피해|신고|취소\s*요청|문의)",
    r"(?:피해자\s*구제|피해\s*구제|명의\s*도용)",
    r"본인\s*(?:사용|결제)?\s*(?:이|가)?\s*아닐\s*시[\s\S]{0,40}(?:신고|피해|취소\s*요청|문의|연락)",
    r"해외\s*승인\s*#\d+",
)

SELF_ALERT_PATTERNS = (
    r"(?:과소비\s*경고|충동\s*구매\s*경고|월말\s*초과\s*예상|목표\s*예산\s*초과|소비\s*경고|지출\s*경고)",
)

# R16: 해외이의제기 반송·취소 등 카드 이의제기 행정 안내 (신규 구매·환불·환불대기 생성 금지)
DISPUTE_NOTICE_PATTERNS = (
    r"(?:해외\s*|매출\s*|거래\s*|카드\s*)?이의\s*(?:제기|신청)[\s\S]{0,80}(?:반송|취소|철회|접수|심사|안내|서류|보완|종결|거절|반려|불가)",
    r"(?:해외\s*|매출\s*|거래\s*|카드\s*)?이의\s*(?:제기|신청)(?:\s*안내|\s*결과)",
    r"차지백\s*(?:신청|접수|심사|반송|취소|안내)",
)

SUBSCRIPTION_OR_UNPAID_RESERVATION_CANCEL_PATTERNS = (
    r"(?:자동\s*갱신|정기\s*결제|구독|멤버십)(?:이|가|을|를)?\s*(?:해지|중단|종료|취소)(?!\s*(?:환불|승인\s*취소|결제\s*취소))",
    r"(?:미결제|미입금|입금\s*기한\s*만료|예약\s*대기|좌석\s*예약|가예약|임시\s*예약)[^\n]*(?:자동\s*취소|만료|해제|취소)",
    r"(?:미결제\s*자동\s*취소|미입금으로\s*주문이\s*자동\s*취소|결제\s*기한\s*만료|입금\s*기한\s*만료)",
)

TRAILING_STATEMENT_GUIDANCE_RE = re.compile(
    r"(?:(?:카드\s*대금|이용\s*대금|월간|이번\s*달)?\s*명세서에서\s*[^\n.]*(?:확인|조회|보실|보세요|가능)[^\n.]*\.?|"
    r"상세\s*내역(?:은|을)\s*[^\n.]*명세서[^\n.]*(?:확인|조회|보세요)[^\n.]*\.?)",
    re.IGNORECASE,
)

# R26: 정상 결제 완료 본문에 덧붙는 현금영수증 발행 부가 문구 (결제 자체를 누락시키지 않도록 분리)
INLINE_CASH_RECEIPT_NOTE_RE = re.compile(
    r"(?:^|\n|\s*[-·/|]\s*)(?:현금\s*영수증\s*(?:[:：]\s*)?(?:발행|발급|자동\s*발행|자진\s*발급|소득\s*공제|지출\s*증빙|신청)[^\n]*)",
    re.IGNORECASE,
)

STANDALONE_TAX_RECEIPT_ALWAYS_PATTERNS = (
    r"세무\s*영수증",
    r"현금\s*영수증\s*[^\n]*(?:발행\s*취소|발급\s*취소|취소\s*안내|합계|발급\s*내역)",
)
STANDALONE_CASH_RECEIPT_PATTERNS = (
    r"현금\s*영수증\s*[^\n]*(?:발행|발급|자진\s*발급|안내)",
)

FUTURE_PROMO_CLAUSE_RE = re.compile(
    r"(?:다음|추후|이후|차회)\s*(?:구매|결제|이용)\s*(?:시|때|에)[^\n.]*\.?|"
    r"[^\n.]*(?:무이자\s*할부|카드\s*할부|신용\s*카드\s*할부)\s*(?:가능|혜택|안내|이벤트|지원|적용\s*가능)[^\n.]*\.?",
    re.IGNORECASE,
)

PAYMENT_REJECTED_PATTERNS = (
    r"(?:결제|승인|거래)(?:가|이|을|를)?\s*(?:거절|실패|차단|불가|오류)(?:되었|됐|됨|했|입니|$|\s|\.|!)",
    r"(?:DCC|해외\s*원화\s*결제)\s*차단",
    r"현지\s*통화\s*(?:재결제|결제)(?:를|을)?\s*(?:권장|권고|안내)",
)

NON_PERSONAL_SPEND_PATTERNS = (
    r"(?:법인\s*카드|회사\s*공용\s*카드|공용\s*카드|기업\s*공용\s*카드)",
    r"(?:모임\s*통장)\s*(?:출금|결제|사용)",
    r"(?:가족\s*카드)\s*(?:승인|결제|사용)",
)

BENEFIT_OR_PUBLIC_REFUND_PATTERNS = (
    r"(?:국세청|종합소득세|연말정산|지방세|부가세)\s*[^\n]*(?:환급|신고\s*접수)",
    r"(?:건강\s*보험|국민건강보험|본인부담상한액)\s*[^\n]*(?:초과금|환급|지급)",
    r"(?:중량\s*차액|차액\s*환급|SSG\s*MONEY\s*[^\n]*(?:환급|적립))",
    r"(?:K-?패스|케이패스|알뜰교통)\s*[^\n]*(?:적립금|캐시백|환급)",
    r"(?:상품권|기프티콘|선물)\s*[^\n]*(?:거절|반환|도착)",
    r"(?:더치페이|정산\s*완료|정산\s*입금)",
)

BILL_OR_RECEIPT_NON_NEW_PATTERNS = (
    r"(?:후불\s*교통\s*(?:이용\s*대금|대금)|교통\s*대금)\s*[^\n]*(?:일괄\s*출금|출금|연체|청구|납부)",
    r"(?:통합\s*영수증|합계\s*청구|일괄\s*청구)",
    r"(?:전자\s*청구서|지방세\s*[^\n]*청구서|학원비\s*청구|교육비\s*[^\n]*납부\s*안내|청구서\s*도착)",
    r"(?:가격\s*인상|유료\s*전환)\s*[^\n]*(?:동의|안내|요청|예정)",
    r"(?:결제\s*수단(?:을|이)?\s*(?:수정|업데이트|교체|변경)|이전\s*구입\s*건[^\n]*미결제)",
    r"(?:일부\s*품절|대체\s*배송)\s*[^\n]*(?:안내|예정|처리)",
)

BILLING_ARREARS_PATTERNS = (
    r"(?:미결제|연체\s*금액|연체\s*중|연체\s*안내|결제\s*예정\s*금액|이용\s*대금\s*명세서|카드\s*대금|청구\s*금액|청구\s*예정|납부\s*기한|과태료|미납\s*통행료|미납\s*내역)",
    r"(?:명세서\s*도착|명세서\s*안내|이용\s*명세서|월간\s*명세서|이번\s*달\s*명세서|다음\s*달\s*명세서|명세서에\s*표시)",
    r"(?:출금\s*예정|자동\s*이체\s*예정|결제\s*대금\s*안내)",
)

CARD_SUSPENSION_PATTERNS = (
    r"(?:신용\s*카드|체크\s*카드|카드)\s*(?:사용\s*중지|이용\s*정지|거래\s*정지|정지\s*안내)",
)

GIFT_RECEIVED_PATTERNS = (
    r"(?:상품권|기프티콘|쿠폰)\s*선물\s*도착|선물\s*금액\s*[:：]",
)

LOAN_PATTERNS = (
    r"(?:단기\s*카드\s*대출|장기\s*카드\s*대출|현금\s*서비스|카드론|신용\s*대출|마이너스\s*통장|대출\s*승인|대출\s*실행|대출금)",
)

INVESTMENT_PATTERNS = (
    r"(?:현금\s*매수\s*체결|현금\s*매도\s*체결|매수\s*체결|매도\s*체결|체결\s*수량|체결\s*단가|주식\s*가격|주가|목표가\s*도달|종목\s*시세)",
)

TELECOM_PLAN_PATTERNS = (
    r"(?:로밍|baro\s+|요금제|부가\s*서비스\s*가입|월\s*정액|데이터\s*요금|초당\s*\d+|가입하신\s*<)",
)

PREAUTH_PATTERNS = (
    r"(?:선\s*승인|가\s*승인|임시\s*승인|보증\s*승인|보증금\s*가승인|예상\s*요금|결제\s*예정\s*요금)",
)

SELLER_NOTICE_PATTERNS = (
    r"(?:구매자(?:가|의)?\s*결제|고객(?:이|의)?\s*결제|신규\s*주문\s*(?:접수|알림|도착)|판매\s*대금|정산\s*(?:예정|입금|완료)|주문이\s*들어왔)",
)

SUMMARY_REPORT_PATTERNS = (
    r"(?:주간|월간|이번\s*주|이번\s*달|지난\s*주|지난\s*달)[^\n]{0,16}(?:요약|리포트|합계|통계|현황)",
    r"(?:외\s*\d+\s*건|총\s*\d+\s*건의?\s*(?:결제|승인|알림|새\s*알림|취소)|\d+\s*건의\s*(?:결제|승인|새\s*알림))",
)

NON_KRW_CURRENCY_PATTERNS = (
    r"결제\s*수단\s*[:：]\s*(?:초코|쿠키|캐시|젤리|코인|포인트|별사탕|원석)",
    r"(?:점검\s*보상|무료\s*보상|이벤트\s*보상)\s*[^\n]*(?:원석|다이아|보석|포인트)",
)

# R14 & C18: 통화 코드 앞표기(USD 1.87, $39.99) 및 뒤표기(39.99(USD), 39.99 USD, 39.99달러) 양방향 인식
FOREIGN_CURRENCY_CODES = r"USD|EUR|JPY|GBP|CNY|AUD|CAD|HKD|SGD|THB|VND|TWD|CHF|MYR|PHP|IDR"
FOREIGN_CURRENCY_PREFIX_RE = re.compile(
    rf"(?<![A-Za-z])({FOREIGN_CURRENCY_CODES}|US\$|\$|€|£|¥)\s*\(?\s*([0-9]+(?:,[0-9]{{3}})*(?:\.[0-9]+)?)\s*\)?",
    re.IGNORECASE,
)
FOREIGN_CURRENCY_SUFFIX_RE = re.compile(
    rf"(?<![0-9,])([0-9]+(?:,[0-9]{{3}})*(?:\.[0-9]+)?)\s*"
    rf"(?:\(\s*({FOREIGN_CURRENCY_CODES}|US\$|\$|€|£|¥|달러|유로|엔|파운드|위안)\s*\)|"
    rf"({FOREIGN_CURRENCY_CODES}|US\$|\$|€|£|¥|달러|유로|엔|파운드|위안)(?![A-Za-z가-힣]))",
    re.IGNORECASE,
)

PROMO_CONDITION_AD_PATTERNS = (
    r"(?:이상\s*결제\s*시|결제하면|결제\s*시\s*[^\n]*(?:캐시백|환급|적립|할인|증정)|실적\s*조건|돌려\s*받|토스\s*프라임)",
    r"(?:최대\s*[0-9,]+\s*원\s*(?:캐시백|환급|적립|혜택|할인|리워드)|수신\s*거부)",
)

NON_PAYMENT_KEYWORDS = (
    "가상계좌 발급", "가상 계좌 발급",
    "이벤트 안내", "혜택 안내", "적립 안내", "캐시백 이벤트",
    "쿠폰 발급", "쿠폰 도착", "쿠폰이 도착", "쿠폰을 드", "쿠폰 받기", "할인 쿠폰!",
    "인증번호", "본인확인", "로그인", "비밀번호", "보안코드",
    "충전완료", "충전되었", "송금받",
    "이자 입금", "이자입금", "이자 지급", "이자지급", "예금이자", "예금 이자",
    "한도 안내",
    "결제 실패", "결제실패", "승인 실패", "승인실패", "승인 거절", "승인거절",
    "결제 거절", "결제거절", "결제 오류", "결제오류", "결제 불가", "결제불가",
    "승인 불가", "승인불가", "한도 초과", "한도초과", "잔액 부족", "잔액부족",
    "거래 거절", "거래거절",
    "결제 요청", "결제요청", "승인 요청", "승인요청", "구매 승인 요청", "승인을 요청",
    "송금 요청", "송금요청", "정산 요청", "정산요청",
    "결제 대기", "결제대기", "결제해 주세요", "결제해주세요",
    "보내주세요", "보내 주세요", "입금해 주세요", "입금해주세요",
)

DEPOSIT_ONLY_KEYWORDS = ("입금", "받았습니다")
TRANSFER_KEYWORDS = ("계좌이체", "이체완료", "이체 완료", "송금완료", "송금 완료", "보냈습니다", "ATM", "현금인출")

VIRTUAL_ACCOUNT_PAYMENT_DONE_RE = re.compile(
    r"(?:주문\s*결제(?:가|이)?\s*완료|구매\s*금액[^\n]{0,20}입금(?:되어|완료)|가상\s*계좌[^\n]{0,20}입금\s*(?:완료|확인)[^\n]{0,20}결제\s*완료)",
    re.IGNORECASE,
)

AD_FOOTER_RE = re.compile(
    r"(?:\n|^)\s*(?:\(광고\)|\[광고\]|혜택\s*안내|이벤트\s*안내|캐시백\s*이벤트)[^\n]*",
    re.IGNORECASE,
)

CANCEL_GUIDANCE_PATTERNS = (
    r"\([^)]*(?:취소|환불|반품|교환)\s*(?:가능|불가|불가능|안내|규정|정책|기간|수수료|무료)[^)]*\)",
    r"\[[^\]]*(?:취소|환불|반품|교환)\s*(?:가능|불가|불가능|안내|규정|정책|기간|수수료|무료)[^\]]*\]",
    r"(?:이|해당|본)\s*(?:상품|제품|티켓|예약|이용권|쿠폰|주문)(?:은|는)[^.\n]*(?:취소|환불|반품|교환)[^.\n]*(?:가능|불가|불가능|어렵|제한|안\s*됨|안됨|할\s*수\s*없)[^.\n]*",
    r"(?:구매|결제|사용|개봉|출발|예약)\s*(?:후|이후)\s*(?:결제\s*|주문\s*|상품\s*)?(?:취소|환불|반품|교환)(?:가|이|는|은)?\s*(?:가능|불가|불가능|제한|어렵|안\s*됨|안됨)[^.\n]*",
    r"(?:주문|결제|예약)?\s*(?:취소|환불|반품|교환)(?:는|은)\s*[^.\n]*(?:가능|마이페이지|고객센터|앱에서|메뉴에서|문의|안내)[^.\n]*",
    r"(?:무료|당일|즉시|언제든|언제든지|\d+\s*(?:일|시간|분)\s*(?:이내|전|전까지)|출발\s*전|사용\s*전|배송\s*전|상영\s*\d+\s*분\s*전)?\s*(?:취소|환불|반품|교환)(?:\s*/\s*(?:취소|환불|반품|교환))?\s*(?:이|가)?\s*(?:가능합니다|가능해요|가능함|가능|할\s*수\s*있|안내|정책|규정|기준|기간|방법|문의|수수료|위약금)",
    r"(?:취소|환불)\s*시\s*(?:수수료|위약금|주의|안내)",
    r"(?:취소|환불)\s*(?:버튼|메뉴|문의|방법|안내|정책|규정|기간|기한)",
)

CANCEL_FAILED_PATTERNS = (
    r"(?:결제\s*취소|승인\s*취소|매출\s*취소|부분\s*취소|부분\s*환불|카드\s*취소|전액\s*취소|전액\s*환불|주문\s*취소|취소|환불|반품)(?:가|이|에|을|를|\s*처리(?:\s*중|가|에)?|\s*요청(?:\s*중|이|에)?|\s*진행(?:\s*중|이|에)?|\s*중)?\s*(?:실패|오류|에러|중단|장애)",
    r"(?:결제\s*취소|승인\s*취소|매출\s*취소|부분\s*취소|부분\s*환불|주문\s*취소|취소|환불|반품)(?:가|이|을|를)?\s*(?:정상(?:적으로)?\s*)?(?:완료|처리|진행|반영|승인|입금|이루어)?\s*(?:되지\s*않|되질\s*않|되지\s*못|지\s*않|안\s*됨|안됨|안\s*되|안되|안\s*됐|안됐|하지\s*못|못\s*했|못했|못\s*하|못하)",
    r"(?:취소|환불)\s*(?:미완료|미처리|미반영)",
    r"(?:결제\s*취소|승인\s*취소|매출\s*취소|부분\s*취소|부분\s*환불|주문\s*취소|취소|환불|반품)(?:\s*(?:요청|신청|처리|건|절차))?(?:가|이|을|를)?\s*(?:거절|반려|거부|철회|원복|보류|불가|불가능|할\s*수\s*없|진행하기\s*어려|어려운\s*상황)",
    r"(?:취소|환불|반품)\s*(?:요청|신청)(?:이|을|를)?\s*(?:취소|철회)",
    r"(?:취소|환불)[^.\n]{0,28}(?:실패(?:했|하였|됨|입니|되었|하여)|오류가\s*발생|에러가\s*발생|완료되지\s*않|처리되지\s*않|진행되지\s*않|반영되지\s*않|이루어지지\s*않|거절되|반려되|거부되|철회되|보류되|불가합니|불가능합니|할\s*수\s*없|진행하기\s*어려)",
)

REFUND_REQUEST_PATTERNS = (
    r"(?:결제\s*취소|승인\s*취소|부분\s*취소|부분\s*환불|취소|환불)\s*(?:처리\s*)?(?:완료\s*)?(?:예상|예정)(?:일|일자|시각|날짜|시간|금액)?",
    r"(?:완료\s*예상일|예상\s*완료일|완료\s*예정일|예정\s*완료일|환불\s*예정\s*금액|환불\s*예상)",
    r"(?:결제\s*취소|승인\s*취소|매출\s*취소|부분\s*취소|부분\s*환불|환불|취소|반품)\s*(?:요청|신청)(?:이|가|을|를)?\s*(?:접수|완료|됨|되었|확인|진행|대기|처리\s*중)?",
    r"(?:결제\s*취소|승인\s*취소|부분\s*취소|부분\s*환불|환불|취소|반품)(?:가|이)?\s*(?:접수|검토\s*결과|심사\s*중|검토\s*중|진행\s*중|진행중|처리\s*중|처리중|대기\s*중|대기중|예정|지연)",
)

EXPLICIT_CANCEL_DONE_PATTERNS = (
    r"(?:전액\s*|부분\s*|결제\s*|승인\s*)?(?:취소|환불)(?:가|이)?\s*(?:정상(?:적으로)?\s*)?(?:처리\s*)?(?:완료(?!\s*(?:예상|예정))(?:되었|됐|됨|입니|$|\s|\.|!)|되었습니다|됐습니다|됨|승인\s*완료)",
    r"(?:환불\s*입금\s*완료|환불\s*입금)(?!\s*(?:예상|예정))",
    r"(?:승인\s*취소|결제\s*취소|매출\s*취소|부분\s*취소|부분\s*환불)(?!\s*(?:요청|신청|접수|예정|예상|대기|심사|검토|진행|처리\s*중|가능|불가|안내|실패|오류|거절|반려|철회|보류))\s*완료(?!\s*(?:예상|예정))",
)

ACTUAL_CANCEL_PATTERNS = (
    r"(?:승인\s*취소|결제\s*취소|매출\s*취소|매입\s*취소|카드\s*취소|체크\s*취소|일시불\s*취소|할부\s*취소|신용\s*취소|해외\s*취소|전액\s*취소|전액\s*환불)(?!\s*(?:요청|신청|접수|예정|예상|대기|심사|검토|진행|가능|불가|안내|실패|오류|거절|반려|철회|보류|미완료|미처리))",
    r"(?:부분\s*취소|부분\s*환불|일부\s*취소|일부\s*환불|부분\s*반품|일부\s*반품|반품\s*(?:완료|승인|취소|처리)|[0-9,]+\s*원\s*반품)(?!\s*(?:요청|신청|접수|예정|예상|대기|심사|검토|진행|가능|불가|안내|실패|오류|거절|반려|철회|보류|미완료|미처리))",
    r"(?:삼성|신한|국민|KB|현대|롯데|하나|우리|농협|NH|비씨|BC|씨티|전북|JB|카드)\s*(?:카드\s*)?(?:\d{2,4}\s*)?취소(?!\s*(?:요청|신청|접수|예정|예상|대기|심사|검토|진행|가능|불가|불가능|안내|실패|오류|거절|반려|철회|보류|미완료|미처리))",
    r"(?:취소|환불)(?:가|이)?\s*(?:정상(?:적으로)?\s*)?(?:처리\s*)?(?:완료(?!\s*(?:예상|예정))(?:되었|됐|됨|입니|$|\s|\.|!)|되었습니다|됐습니다|됨|입금\s*완료|입금)",
    r"(?:결제|승인|주문|금액)(?:이|가)?\s*(?:취소|환불)(?!\s*(?:는|은|가능|불가|요청|신청|접수|예정|예상|대기|수수료|안내|실패|오류|거절|반려|철회|보류|되지\s*않|안\s*됨|안됨))",
    r"(?:취소\s*금액|환불\s*금액|취소액|환불액|취소\s*번호|환불\s*번호|취소\s*승인\s*번호|환불\s*승인\s*번호)",
    r"(?:\(\s*(?:취소|부분\s*취소|부분\s*환불|환불)\s*\)|\[\s*(?:취소|부분\s*취소|부분\s*환불|환불)\s*\])",
    r"[0-9,]+\s*원\s*(?:이|가)?\s*(?:취소|환불)(?!\s*(?:가능|불가|요청|신청|접수|예정|예상|대기|수수료|안내|실패|오류|거절|반려|철회|보류|되지\s*않|안\s*됨|안됨))",
    r"(?:취소|환불)\s*[:：]?\s*-?\s*(?:₩|KRW\s*)?[0-9,]+\s*원",
    r"(?:취소\s*승인|승인\s*번호.*취소)",
)

PARTIAL_REFUND_KEYWORDS = (
    "부분취소", "부분 취소", "부분환불", "부분 환불",
    "일부취소", "일부 취소", "일부환불", "일부 환불",
    "부분반품", "부분 반품", "일부반품", "일부 반품",
)

MALFORMED_KRW_AMOUNT_RE = re.compile(
    r"(?<![0-9,])\d+(?:,(?:\d{1,2}|\d{4,})|,,+\d+)\s*원(?![가-힣])"
)

CANCEL_AMOUNT_MISSING_RE = re.compile(
    r"(?:취소\s*금액|환불\s*금액|부분\s*취소\s*금액|이번\s*취소(?:액|금액)?)\s*[:：]?\s*(?:미표시|미정|확인\s*불가|없음|미확인)",
    re.IGNORECASE,
)

ORIGINAL_AMOUNT_LABEL_RE = re.compile(
    r"(?:원\s*승인\s*(?:금액|액)|원\s*결제\s*(?:금액|액)|원\s*거래\s*(?:금액|액)|최초\s*(?:결제|승인)\s*(?:금액|액))"
    r"\s*[:：]?\s*-?\s*(?:₩|KRW\s*)?[0-9,]+\s*원?",
    re.IGNORECASE,
)

STRICT_NUM = r"(?<![0-9,])([0-9]{1,3}(?:,[0-9]{3})+|[0-9]+)(?![0-9,])"

NOISE_AMOUNT_PREFIX = (
    "잔액", "잔여", "누적", "누계", "할인", "쿠폰", "적립", "포인트",
    "캐시백", "남은", "한도", "예정", "수수료", "배송비", "혜택", "최대", "충전",
    "원승인", "원결제", "원거래", "총취소", "총환불",
)
STRICT_NOISE_PREFIX = ("누적", "누계", "잔액", "잔여", "한도", "예정", "포인트", "적립", "쿠폰", "할인", "캐시백", "충전", "원승인", "원결제", "원거래")

QUICK_MART_KEYWORDS = ("b마트", "비마트", "배민스토어", "요마트", "이마트몰", "홈플러스 익스프레스", "gs더프레시", "컬리")
HOUSEHOLD_ITEM_KEYWORDS = (
    "세탁세제", "주방세제", "섬유유연제", "세제", "화장지", "휴지", "물티슈",
    "샴푸", "린스", "트리트먼트", "바디워시", "치약", "칫솔", "비누", "수세미",
    "생필품", "기저귀", "생리대", "건전지", "종량제", "청소", "락스",
)
# 영문 표기(COUPANG EATS)도 배달로 본다. (2026-12-13 추가)
DELIVERY_APP_KEYWORDS = ("쿠팡이츠", "coupang eats", "coupangeats", "배달의민족", "배민", "요기요", "땡겨요", "먹깨비")
NON_BRANCH_WORDS = ("상점", "서점", "백화점", "편의점", "가맹점", "면세점", "음식점", "전문점", "주점")

CATEGORY_RULES = [
    (QUICK_MART_KEYWORDS, ("생활/마트", "예")),
    (HOUSEHOLD_ITEM_KEYWORDS, ("생활/마트", "예")),
    (DELIVERY_APP_KEYWORDS, ("외식", "예")),
    # 카카오톡 선물하기 등 모바일 선물: 상품이 음식 쿠폰이어도 '선물 구매(온라인 쇼핑)'로 본다.
    (("선물하기", "기프티콘", "기프티쇼", "모바일상품권", "모바일 상품권"), ("쇼핑", "예")),
    (("쿠팡플레이", "coupang play", "coupangplay", "인터파크티켓", "인터파크 티켓", "넷플릭스", "유튜브 프리미엄", "youtube premium", "티빙", "웨이브", "디즈니플러스", "멜론", "스포티파이", "듀오링고", "duolingo"), ("구독/여가", "예")),
    (("google play", "구글플레이", "원신", "hoyoverse", "steam", "스팀", "넥슨", "riot", "라이엇", "app store", "nintendo", "playstation", "블리자드", "별빛게임즈"), ("게임", "예")),
    (("교보문고", "알라딘", "예스24", "yes24", "리디", "밀리의서재", "영풍문고", "시험서점", "솔빛서점", "모래서점", "서점"), ("도서", "예")),
    (("카카오t", "카카오택시", "우버", "타다", "티머니", "코레일", "srt", "ktx", "고속버스", "시외버스", "지하철", "대중교통", "주유소", "주차장", "철도"), ("교통", "아니오")),
    (("gs25", "cu", "씨유", "bgf리테일", "세븐일레븐", "이마트24", "미니스톱", "편의점", "이마트", "홈플러스", "롯데마트", "다이소"), ("생활/마트", "아니오")),
    (("스타벅스", "투썸", "메가커피", "컴포즈", "빽다방", "이디야", "할리스", "폴바셋", "카페", "커피", "식당", "치킨", "피자", "버거", "맥도날드", "롯데리아", "서브웨이", "김밥", "분식", "베이커리", "파리바게뜨", "뚜레쥬르", "국밥", "라멘", "초밥", "족발", "보쌈", "붕어빵", "회식", "모임", "술집", "호프", "포차"), ("외식", "아니오")),
    # 쇼핑몰. 카드 문자·카드앱에는 영문(COUPANG)이나 결제 대행사 이름(쿠페이)으로 찍히기도 해서 함께 넣는다. (2026-12-13 보강)
    (("올리브영", "쿠팡", "coupang", "쿠페이", "coupay", "네이버쇼핑", "네이버스토어", "스마트스토어", "무신사", "지그재그", "에이블리",
      "지마켓", "g마켓", "gmarket", "11번가", "ssg", "옥션", "auction", "아마존", "amazon", "알리익스프레스", "aliexpress", "테무", "temu",
      "오늘의집", "인터파크", "interpark", "29cm", "w컨셉", "wconcept", "롯데on", "롯데온", "kream", "브랜디",
      "백화점", "아울렛", "유니클로", "자라", "나이키", "아고다", "agoda"), ("쇼핑", "예")),
]

# 네이버페이로 낸 결제: 카드 문자에는 가맹점이 '네이버페이'·'네이버파이낸셜'로만 찍히고,
# 네이버페이 앱 알림에는 스마트스토어 가게 이름만 나와 위 규칙으로는 분류가 안 된다(→ '미상').
# 네이버페이는 대부분 온라인 쇼핑 결제이므로, 다른 규칙에 안 걸리고 '현장결제' 표시가 없으면 '쇼핑·온라인'으로 본다. (2026-12-13 추가)
NAVERPAY_KEYWORDS = ("네이버페이", "naverpay", "naver pay", "네이버파이낸셜", "naver financial", "naverfinancial", "네이버 주식회사", "네이버(주)", "naver")
NAVERPAY_PACKAGES = ("com.naverfin.payapp", "com.nhn.android.search")
NAVERPAY_OFFLINE_RE = re.compile(r"현장\s*결제|오프라인|매장\s*결제|qr\s*결제|바코드\s*결제")

# 쇼핑이 아닌 곳(병원·미용실·멤버십 등). 어느 결제 앱·카드로 냈든 가맹점 이름으로만 판단한다. (2026-12-13 추가)
# 본문 전체를 보면 '멤버십 적립' 같은 안내 문구 때문에 일반 쇼핑 결제까지 걸리므로 보지 않는다.
# _W: 단어가 끝나거나 지점 이름이 이어질 때만 인정('치과용', '병원놀이', '마사지기'는 제외)
# _E: 이름이 거기서 끝나거나 바로 뒤가 지점일 때만 인정('헤어 에센스', '네일 스티커' 같은 상품은 제외)
_W = r"(?![가-힣a-z0-9])"
_W = rf"(?:{_W}|(?=[가-힣0-9]{{1,8}}점{_W}))"
_E = r"(?=\s*$|\s*[가-힣a-z0-9]{1,10}점\s*$)"
SHOP_NAME_RE = re.compile(r"선물|상품권|기프티콘|스토어|쇼핑|마켓|몰(?!점)|용품|재료|장난감|화장품|코스메틱|도매|매점")
NON_SHOPPING_RULES = (
    # (가맹점 이름 규칙, (분류, 온라인 여부)). 위에서부터 먼저 맞는 것을 쓴다.
    # '의료/건강'·'고정지출'은 분석 모듈의 WARNING_EXCLUDED에 있어 총지출에만 들어가고 과소비 판단에서는 빠진다.
    (re.compile(
        rf"병원{_W}|의원{_W}|(?:치|안|내|외|피부|이비인후|소아|청소년|산부인|비뇨기|비뇨의학|정신건강의학|마취통증의학|재활의학|가정의학)과{_W}"
        rf"|약국{_W}|보건소|건강검진|검진센터|산후조리원"
    ), ("의료/건강", "아니오")),
    (re.compile(
        # 보험·공과금·통신·세금
        r"(?:생명|손해|화재|건강)보험|보험료|삼성화재|메리츠화재|현대해상|국민연금|관리비|도시가스|한국전력|(?:전기|수도|가스|통신|휴대폰)\s*요금"
        r"|sk\s*텔레콤|(?<![a-z0-9])skt(?![a-z0-9])|(?:lg|엘지)\s*(?:유플러스|u\+)|(?<![a-z0-9])kt(?=\s*$|\s*(?:통신|모바일))"
        r"|지방세|국세|과태료|범칙금|해피빈|기부금|후원금"
        # 교육비
        rf"|학원{_W}|교습소{_W}|유치원{_W}|어린이집{_W}|수강료|등록금"
    ), ("고정지출", "모름")),
    (re.compile(
        # 미용·생활 서비스
        rf"미용실|미용원|헤어(?:샵|숍|살롱)|(?<=[가-힣a-z])헤어{_W}|헤어{_E}|이발소|이용원|바버(?:샵|숍)"
        rf"|네일(?:샵|숍|아트{_E})|네일{_E}|왁싱(?:샵|숍)|왁싱{_E}|속눈썹{_E}|에스테틱{_E}|피부\s*관리(?:실|샵|숍)|마사지(?:샵|숍)|마사지{_E}"
        r"|세탁소|세차장|카센터|정비소|사진관"
    ), ("생활/마트", "아니오")),
    (re.compile(
        r"^(?:네이버\s*)?(?:플러스\s*)?멤버십|웹툰|웹소설|네이버\s*시리즈|cgv|메가박스|롯데시네마"
        rf"|호텔{_E}|펜션{_E}|리조트{_E}|모텔{_E}|게스트\s*하우스{_E}|캠핑장{_E}|글램핑{_E}"
    ), ("구독/여가", "예")),
    (re.compile(
        r"영화관|노래방|노래연습장|pc방|피시방|볼링장"
        rf"|헬스장{_W}|피트니스{_E}|필라테스{_E}|요가원{_W}|요가{_E}|수영장{_E}|태권도{_E}"
    ), ("구독/여가", "아니오")),
    (re.compile(rf"레스토랑{_W}|음식점{_W}|횟집{_W}|고깃집{_W}|주점{_W}"), ("외식", "아니오")),
    # 무엇을 예약했는지 알 수 없는 네이버 예약은 쇼핑으로 보지 않고 '미상'으로 둔다
    (re.compile(r"네이버\s*예약"), ("미상", "모름")),
)


def _match_non_shopping(merchant: str) -> tuple[str, str] | None:
    """쇼핑이 아닌 곳이면 (분류, 온라인 여부), 쇼핑몰이거나 알 수 없으면 None."""
    m = re.sub(r"\s+", " ", str(merchant or "")).strip().lower()
    if not m or SHOP_NAME_RE.search(m):
        return None
    for pattern, result in NON_SHOPPING_RULES:
        if pattern.search(m):
            return result
    return None


def non_shopping_category(merchant: str) -> str | None:
    """가맹점이 쇼핑이 아닌 곳이면 그 분류를, 아니면(쇼핑몰이거나 알 수 없으면) None을 돌려준다."""
    found = _match_non_shopping(merchant)
    return found[0] if found else None


MERCHANT_NOISE_TOKENS = (
    "신한카드", "KB국민체크", "KB국민카드", "국민카드", "현대카드", "삼성카드", "롯데카드",
    "하나카드", "우리카드", "농협카드", "카카오페이머니", "카카오페이", "네이버페이머니",
    "네이버페이포인트", "네이버페이", "토스페이머니", "토스페이", "토스뱅크카드", "토스뱅크",
    "토스카드", "카카오뱅크", "삼성페이", "삼성월렛", "삼성 월렛", "Samsung Wallet", "samsung wallet",
    "체크카드", "신용카드", "승인취소", "결제취소", "부분취소", "부분환불",
    "매출취소", "매입취소", "일시불취소", "할부취소", "결제완료", "결제 완료",
    "자동결제가 완료되었습니다", "자동결제되었습니다", "자동결제",
    "결제되었습니다", "결제 되었습니다", "결제가 완료되었습니다", "결제가 취소되었습니다",
    "결제했어요", "결제됐어요", "결제되었어요", "사용했어요", "승인됐어요", "승인되었어요",
    "출금됐어요", "출금되었어요", "페이머니 충전 후",
    "현금영수증 발행", "현금영수증 발급", "현금영수증 자진발급", "현금영수증", "소득공제", "지출증빙",
    "환불되었습니다", "환불 완료", "환불완료", "취소되었습니다", "취소완료", "취소 완료",
    "실결제금액", "총결제금액", "최종 카드결제금액", "카드결제금액", "결제금액", "승인금액",
    "원승인금액", "원결제금액", "취소금액", "환불금액", "충전금액", "구매금액", "상품금액",
    "주문금액", "즉시할인", "결제일시", "취소일시", "주문일시", "승인일시",
    "무이자할부", "무이자 할부", "쿠폰적용", "쿠폰 적용", "할인적용", "할인 적용",
    "적용 후", "할인", "전액", "부분", "일부", "결제", "승인", "취소", "환불", "출금",
    "사용", "일시불", "할부", "누적", "누계", "잔액", "잔여", "충전", "페이머니", "완료",
    "이번", "금번", "입금되어", "입금", "확인", "안내", "주문", "했어요", "됐어요", "되었습니다",
)

UI_CTA_NOISE_RE = re.compile(
    r"(?:(?:자세한|상세한|상세|결제|이용|거래|승인|취소|환불)\s*)*"
    r"(?:내역|영수증)(?:을|은|이|도|의)?\s*(?:확인|조회|보기|보시|열기)[^\n]*|"
    r"(?:눌러서|터치하여|클릭하여|탭하여)\s*(?:확인|조회|보기)[^\n]*|"
    r"(?:자세히|상세)\s*보기",
    re.IGNORECASE,
)

GENERIC_TITLE_MERCHANTS = {
    "토스", "삼성페이", "삼성월렛", "samsung wallet", "카카오페이", "네이버페이",
    "결제", "결제 완료", "결제완료", "승인", "승인 완료", "알림", "알림톡", "신한sol페이", "kb pay", "kbpay",
    "내역", "결제 내역", "결제내역", "결제 내역 확인", "상세 내역", "이용 내역", "거래 내역", "영수증",
}


def _lookup_finance_package(package_name: str):
    info = FINANCE_PACKAGES.get(package_name)
    if info:
        return info
    low = (package_name or "").strip().lower()
    for prefix, default_info in OFFICIAL_BANK_NAMESPACE_PREFIXES:
        if low.startswith(prefix) and any(tok in low[len(prefix):] for tok in OFFICIAL_BANK_NAMESPACE_TOKENS):
            return default_info
    return None


def sanitize_posted_at_ms(posted_at_ms) -> int | None:
    if posted_at_ms is None or isinstance(posted_at_ms, bool):
        return None
    try:
        val = int(float(str(posted_at_ms).strip()))
    except (ValueError, TypeError, OverflowError):
        return None
    if val <= 0:
        return None
    if 1_000_000_000 <= val < 10_000_000_000:
        val *= 1000
    if not (946_684_800_000 <= val <= 4_102_444_800_000):
        return None
    return val


def _strip_cancel_guidance(text: str) -> str:
    cleaned = text
    for pat in CANCEL_GUIDANCE_PATTERNS:
        cleaned = re.sub(pat, " ", cleaned, flags=re.IGNORECASE)
    return cleaned


def _has_negative_payment_amount(text: str) -> bool:
    for m in re.finditer(rf"(?:^|[\s(])-\s*(?:₩|KRW\s*)?{STRICT_NUM}\s*원", text):
        prefix = _local_prefix(text, m.start(), 12)
        suffix = text[m.end():min(len(text), m.end() + 8)]
        if any(n in prefix for n in ("할인", "쿠폰", "포인트", "적립", "캐시백", "잔액", "누적", "혜택", "수수료", "충전")):
            continue
        if any(s in suffix for s in ("할인", "쿠폰", "포인트", "적립")):
            continue
        val = int(m.group(1).replace(",", ""))
        if 1 <= val <= 50_000_000:
            return True
    return False


def _classify_single_clause(clause: str) -> str:
    if not clause.strip():
        return "neutral"
    if any(re.search(pat, clause, re.IGNORECASE) for pat in CANCEL_FAILED_PATTERNS):
        return "cancel_failed"
    is_request = any(re.search(pat, clause, re.IGNORECASE) for pat in REFUND_REQUEST_PATTERNS)
    without_req = clause
    for pat in REFUND_REQUEST_PATTERNS:
        without_req = re.sub(pat, " ", without_req, flags=re.IGNORECASE)
    explicit_done = any(re.search(pat, without_req, re.IGNORECASE) for pat in EXPLICIT_CANCEL_DONE_PATTERNS)
    if is_request and not explicit_done:
        return "refund_requested"
    if any(re.search(pat, clause, re.IGNORECASE) for pat in ACTUAL_CANCEL_PATTERNS):
        return "actual_cancel"
    if _has_negative_payment_amount(clause):
        return "actual_cancel"
    return "neutral"


def classify_cancel_intent(full_text: str) -> str:
    probe = _strip_cancel_guidance(full_text)
    clauses = [c.strip() for c in re.split(r"(?:\n+|[.!?。]+)", probe) if c.strip()]
    clause_states = [_classify_single_clause(c) for c in clauses]
    non_neutral = [(i, st) for i, st in enumerate(clause_states) if st != "neutral"]
    if non_neutral:
        last_idx, last_st = non_neutral[-1]
        if last_st == "actual_cancel":
            prior_non_actual = [(i, st) for i, st in non_neutral if st in ("refund_requested", "cancel_failed")]
            if prior_non_actual:
                last_fail_or_req_idx = prior_non_actual[-1][0]
                later_clauses = [clauses[i] for i, st in non_neutral if i > last_fail_or_req_idx and st == "actual_cancel"]
                if any(
                    any(re.search(pat, lc, re.IGNORECASE) for pat in EXPLICIT_CANCEL_DONE_PATTERNS)
                    for lc in later_clauses
                ):
                    return "actual_cancel"
                prior_sts = [st for _, st in prior_non_actual]
                return "cancel_failed" if "cancel_failed" in prior_sts else "refund_requested"
            return "actual_cancel"
        if last_st == "cancel_failed":
            return "cancel_failed"
        if last_st == "refund_requested":
            if any(st == "cancel_failed" for _, st in non_neutral[:-1]):
                return "cancel_failed"
            return "refund_requested"
    whole_state = _classify_single_clause(probe)
    if whole_state != "neutral":
        return whole_state
    return "approved"


def _local_prefix(text: str, pos: int, max_len: int = 12) -> str:
    chunk = text[max(0, pos - max_len):pos]
    for sep in ("\n", "/", "|", "·", ","):
        if sep in chunk:
            chunk = chunk.rsplit(sep, 1)[-1]
    return chunk


def _normalize_foreign_currency(tok: str) -> str:
    t = (tok or "").strip()
    sym_map = {
        "$": "USD", "US$": "USD", "us$": "USD", "달러": "USD",
        "€": "EUR", "유로": "EUR",
        "£": "GBP", "파운드": "GBP",
        "¥": "JPY", "엔": "JPY",
        "위안": "CNY",
    }
    return sym_map.get(t, t.upper())


def extract_foreign_amount(text: str) -> tuple[str, float] | None:
    """해외 승인 외화 통화와 금액 추출: 'USD 1.87', '$39.99', '39.99(USD)', '39.99 USD', '39.99달러' 모두 지원."""
    src = text or ""
    m_pre = FOREIGN_CURRENCY_PREFIX_RE.search(src)
    if m_pre:
        cur = _normalize_foreign_currency(m_pre.group(1))
        try:
            val = float(m_pre.group(2).replace(",", ""))
        except ValueError:
            val = 0.0
        if val > 0:
            return cur, val

    m_suf = FOREIGN_CURRENCY_SUFFIX_RE.search(src)
    if m_suf:
        cur_tok = m_suf.group(2) or m_suf.group(3) or ""
        cur = _normalize_foreign_currency(cur_tok)
        try:
            val = float(m_suf.group(1).replace(",", ""))
        except ValueError:
            val = 0.0
        if val > 0:
            return cur, val
    return None


def extract_cumulative_cancel_krw(text: str) -> int | None:
    if not isinstance(text, str):
        return None
    pats = (
        rf"(?:누적\s*(?:부분\s*)?(?:취소|환불)(?:\s*금액|\s*액)?|(?:취소|환불)\s*(?:누적|누계|합계)(?:\s*금액|\s*액)?|총\s*(?:취소|환불)\s*(?:금액|액))"
        rf"\s*[:：]?\s*-?\s*(?:₩|KRW\s*)?{STRICT_NUM}\s*원?",
    )
    for pat in pats:
        for m in re.finditer(pat, text, re.IGNORECASE):
            val = int(m.group(1).replace(",", ""))
            if 1 <= val <= 50_000_000:
                return val
    return None


def _strip_cumulative_cancel_spans(text: str) -> str:
    return re.sub(
        r"(?:누적\s*(?:부분\s*)?(?:취소|환불)(?:\s*금액|\s*액)?|(?:취소|환불)\s*(?:누적|누계|합계)(?:\s*금액|\s*액)?|총\s*(?:취소|환불)\s*(?:금액|액))"
        r"\s*[:：]?\s*-?\s*(?:₩|KRW\s*)?[0-9,]+\s*원?",
        " ",
        text,
        flags=re.IGNORECASE,
    )


def _strip_original_and_remaining_spans(text: str) -> str:
    s = ORIGINAL_AMOUNT_LABEL_RE.sub(" ", text)
    s = re.sub(
        r"(?:취소\s*후\s*)?(?:잔여|남은)\s*(?:결제\s*|승인\s*)?(?:금액|액)"
        r"\s*[:：]?\s*-?\s*(?:₩|KRW\s*)?[0-9,]+\s*원?",
        " ",
        s,
        flags=re.IGNORECASE,
    )
    return s


def extract_amount_krw(text: str, is_cancel_context: bool | None = None) -> int | None:
    if not isinstance(text, str):
        text = str(text or "")
    if is_cancel_context is None:
        is_cancel_context = (classify_cancel_intent(text) == "actual_cancel")

    if MALFORMED_KRW_AMOUNT_RE.search(text):
        cleaned_check = MALFORMED_KRW_AMOUNT_RE.sub(" ", text)
        if not re.search(rf"{STRICT_NUM}\s*원", cleaned_check):
            return None

    if is_cancel_context:
        if CANCEL_AMOUNT_MISSING_RE.search(text):
            return None

        probe = _strip_original_and_remaining_spans(_strip_cumulative_cancel_spans(text))

        this_cancel_pat = (
            rf"(?:이번|금번|금회|추가|당회)\s*(?:부분\s*)?(?:취소|환불)\s*(?:금액|액)?\s*[:：]?\s*-?\s*(?:₩|KRW\s*)?{STRICT_NUM}\s*원?"
        )
        for m in re.finditer(this_cancel_pat, probe, re.IGNORECASE):
            val = int(m.group(1).replace(",", ""))
            if 1 <= val <= 50_000_000:
                return val

        cancel_patterns = [
            rf"(?:부분\s*취소\s*금액|부분\s*환불\s*금액|취소\s*금액|환불\s*금액|결제\s*취소|승인\s*취소|취소액|환불액)"
            rf"\s*[:：]\s*-?\s*(?:₩|KRW\s*)?{STRICT_NUM}\s*원?",
            rf"(?:부분\s*취소\s*금액|부분\s*환불\s*금액|취소\s*금액|환불\s*금액|취소액|환불액)"
            rf"\s*-?\s*(?:₩|KRW\s*)?{STRICT_NUM}\s*원?",
            rf"(?:승인\s*취소|결제\s*취소|부분\s*취소|부분\s*환불|매출\s*취소|일부\s*취소|일부\s*환불|취소\s*완료|환불\s*완료|취소|환불)"
            rf"\s*[:：]?\s*(?:[가-힣]\*[가-힣]\s*)?-?\s*(?:₩|KRW\s*)?{STRICT_NUM}\s*원",
            rf"-?\s*(?:₩|KRW\s*)?{STRICT_NUM}\s*원\s*"
            r"(?:\((?:취소|부분\s*취소|부분\s*환불|환불)\)|(?:이|가)?\s*(?:부분\s*취소|부분\s*환불|일부\s*취소|일부\s*환불|승인\s*취소|결제\s*취소|취소|환불|반품))",
            rf"(?:^|[\s(])-\s*(?:₩|KRW\s*)?{STRICT_NUM}\s*원",
        ]
        for pat in cancel_patterns:
            for m in re.finditer(pat, probe, re.IGNORECASE):
                prefix = _local_prefix(probe, m.start(), 10)
                if any(n in prefix for n in ("누적", "누계", "잔액", "잔여", "한도", "예정", "할인", "쿠폰", "포인트", "충전", "원승인", "원결제", "원거래")):
                    continue
                val = int(m.group(1).replace(",", ""))
                if 1 <= val <= 50_000_000:
                    return val

        for m in re.finditer(rf"-?\s*{STRICT_NUM}\s*원", probe):
            prefix = _local_prefix(probe, m.start(), 10)
            suffix = probe[m.end():min(len(probe), m.end() + 8)]
            if any(n in prefix for n in NOISE_AMOUNT_PREFIX):
                continue
            if any(s in suffix for s in ("할인", "쿠폰", "적립", "포인트")):
                continue
            val = int(m.group(1).replace(",", ""))
            if 1 <= val <= 50_000_000:
                return val
        return None

    actual_pat = (
        rf"(?:실\s*결제\s*금액|최종\s*(?:카드\s*)?결제\s*금액|실\s*결제액|이번\s*결제\s*금액|카드\s*결제\s*금액)"
        rf"\s*[:：]?\s*-?\s*(?:₩|KRW\s*)?{STRICT_NUM}\s*원?"
    )
    for m in re.finditer(actual_pat, text, re.IGNORECASE):
        val = int(m.group(1).replace(",", ""))
        if val == 0:
            return None
        if 1 <= val <= 50_000_000:
            return val

    strict_label_pat = (
        rf"(?:총\s*결제\s*금액|결제\s*금액|구매\s*금액|승인\s*금액|출금\s*금액|결제액|승인액)"
        rf"\s*[:：]?\s*-?\s*(?:₩|KRW\s*)?{STRICT_NUM}\s*원?"
    )
    for m in re.finditer(strict_label_pat, text, re.IGNORECASE):
        prefix = _local_prefix(text, m.start(), 8)
        if any(n in prefix for n in ("누적", "누계", "잔액", "잔여", "한도", "예정", "충전", "원승인", "원결제")):
            continue
        val = int(m.group(1).replace(",", ""))
        if 1 <= val <= 50_000_000:
            return val

    usage_pat = rf"사용\s*금액\s*[:：]?\s*-?\s*(?:₩|KRW\s*)?{STRICT_NUM}\s*원?"
    for m in re.finditer(usage_pat, text, re.IGNORECASE):
        prefix = _local_prefix(text, m.start(), 8)
        if any(n in prefix for n in STRICT_NOISE_PREFIX):
            continue
        val = int(m.group(1).replace(",", ""))
        if 1 <= val <= 50_000_000:
            return val

    action_patterns = [
        rf"(?:결제\s*완료|자동\s*결제|승인|결제|출금)\s*(?:[가-힣]\*[가-힣]\s*)?-?\s*(?:₩|KRW\s*)?{STRICT_NUM}\s*원",
        rf"-?\s*(?:₩|KRW\s*)?{STRICT_NUM}\s*원\s*(?:\((?:일시불|할부|무이자\s*할부|\d+개월(?:\s*무이자)?(?:\s*할부)?|쿠폰\s*적용[^)]*)\)|(?:이|가)?\s*(?:일시불\s*승인|일시불|할부\s*\d+개월|자동\s*결제|결제|승인|출금|사용|입금되어))",
    ]
    for pat in action_patterns:
        for m in re.finditer(pat, text, re.IGNORECASE):
            prefix = _local_prefix(text, m.start(), 8)
            if any(n in prefix for n in STRICT_NOISE_PREFIX):
                continue
            val = int(m.group(1).replace(",", ""))
            if 1 <= val <= 50_000_000:
                return val

    general_patterns = [
        rf"-?\s*{STRICT_NUM}\s*원",
        rf"(?:₩|KRW)\s*-?\s*{STRICT_NUM}",
        rf"-?\s*{STRICT_NUM}\s*KRW",
    ]
    candidates = []
    for pat in general_patterns:
        for m in re.finditer(pat, text, re.IGNORECASE):
            prefix = _local_prefix(text, m.start(), 10)
            suffix = text[m.end():min(len(text), m.end() + 8)]
            if any(n in prefix for n in NOISE_AMOUNT_PREFIX):
                continue
            if any(s in suffix for s in ("할인", "쿠폰", "적립", "포인트")):
                continue
            val = int(m.group(1).replace(",", ""))
            if 1 <= val <= 50_000_000:
                candidates.append((m.start(), val))

    if candidates:
        candidates.sort(key=lambda x: x[0])
        return candidates[0][1]
    return None


def _extract_cancel_no(full_text: str) -> str:
    m = re.search(
        r"(?:취소\s*승인\s*번호|환불\s*승인\s*번호|취소\s*번호|환불\s*번호|취소\s*NO\.?|환불\s*NO\.?|"
        r"cancel\s*(?:no\.?|id|#)|refund\s*(?:no\.?|id|#))\s*[:：#]?\s*([A-Za-z0-9\-*]{2,24})",
        full_text,
        re.IGNORECASE,
    )
    return m.group(1).strip() if m else ""


def _extract_approval_no(full_text: str) -> str:
    m_orig = re.search(
        r"(?:원\s*거래\s*승인\s*번호|원\s*승인\s*번호)\s*[:：#]?\s*([A-Za-z0-9\-*]{4,24})",
        full_text,
        re.IGNORECASE,
    )
    if m_orig:
        return m_orig.group(1).strip()
    cleaned = re.sub(
        r"(?:취소\s*승인\s*번호|환불\s*승인\s*번호)\s*[:：#]?\s*[A-Za-z0-9\-*]{2,24}",
        " ",
        full_text,
        flags=re.IGNORECASE,
    )
    m = re.search(r"(?:승인\s*번호|거래\s*번호|승인\s*NO\.?)\s*[:：#]?\s*([A-Za-z0-9\-*]{4,24})", cleaned, re.IGNORECASE)
    return m.group(1).strip() if m else ""


def _extract_order_no(full_text: str) -> str:
    m = re.search(r"(?:주문\s*번호|결제\s*번호|order\s*(?:no\.?|id|#))\s*[:：#]?\s*([A-Za-z0-9\-*]{4,24})", full_text, re.IGNORECASE)
    return m.group(1).strip() if m else ""


def _parse_single_datetime_match(chunk: str, now_kst: datetime) -> tuple[str, str] | None:
    m_full = re.search(r"(20\d{2})[./-](\d{1,2})[./-](\d{1,2})\s+(\d{1,2}):(\d{2})(?::(\d{2}))?", chunk)
    if m_full:
        y, mo, d, hh, mm, ss = m_full.groups()
        try:
            dt = datetime(int(y), int(mo), int(d), int(hh), int(mm), int(ss or 0), tzinfo=KST)
            return dt.strftime("%Y-%m-%d"), dt.strftime("%H:%M:%S")
        except ValueError:
            pass

    m_ko = re.search(
        r"(?:(20\d{2})\s*년\s*)?(\d{1,2})\s*월\s*(\d{1,2})\s*일(?:\s*\([월화수목금토일]\))?\s*"
        r"(오전|오후|낮|밤|새벽|저녁|AM|PM)?\s*(\d{1,2})\s*시(?:\s*(\d{1,2})\s*분)?(?:\s*(\d{1,2})\s*초)?",
        chunk,
        re.IGNORECASE,
    )
    if m_ko:
        y_s, mo_s, d_s, meridiem, hh_s, mm_s, ss_s = m_ko.groups()
        hh = int(hh_s)
        mm = int(mm_s or 0)
        ss = int(ss_s or 0)
        mer = (meridiem or "").strip().lower()
        if mer in ("오후", "pm", "저녁", "밤") and 1 <= hh <= 11:
            hh += 12
        elif mer in ("오전", "am", "새벽") and hh == 12:
            hh = 0
        year = int(y_s) if y_s else now_kst.year
        try:
            candidate = datetime(year, int(mo_s), int(d_s), hh, mm, ss, tzinfo=KST)
            if not y_s and (candidate - now_kst) > timedelta(days=1):
                candidate = datetime(year - 1, int(mo_s), int(d_s), hh, mm, ss, tzinfo=KST)
            return candidate.strftime("%Y-%m-%d"), candidate.strftime("%H:%M:%S")
        except ValueError:
            pass

    m_short = re.search(r"(?<!\d)(\d{1,2})[./-](\d{1,2})\s+(\d{1,2}):(\d{2})(?::(\d{2}))?", chunk)
    if m_short:
        mo, d, hh, mm, ss = m_short.groups()
        year = now_kst.year
        try:
            candidate = datetime(year, int(mo), int(d), int(hh), int(mm), int(ss or 0), tzinfo=KST)
            if (candidate - now_kst) > timedelta(days=1):
                year -= 1
                candidate = datetime(year, int(mo), int(d), int(hh), int(mm), int(ss or 0), tzinfo=KST)
            return candidate.strftime("%Y-%m-%d"), candidate.strftime("%H:%M:%S")
        except ValueError:
            pass

    return None


def _extract_datetime_kst(full_text: str, posted_at_ms: int | None) -> tuple[str, str, str]:
    safe_ms = sanitize_posted_at_ms(posted_at_ms)
    if safe_ms is not None:
        try:
            now_kst = datetime.fromtimestamp(safe_ms / 1000, tz=KST)
            fallback_src = "posted_at"
        except (OSError, OverflowError, ValueError):
            now_kst = datetime.now(KST)
            fallback_src = "fallback_now"
    else:
        now_kst = datetime.now(KST)
        fallback_src = "fallback_now"

    dt_body = (
        r"(?:20\d{2}[./-]\d{1,2}[./-]\d{1,2}\s+\d{1,2}:\d{2}(?::\d{2})?|"
        r"(?:20\d{2}\s*년\s*)?\d{1,2}\s*월\s*\d{1,2}\s*일(?:\s*\([월화수목금토일]\))?\s*(?:오전|오후|낮|밤|새벽|저녁|AM|PM)?\s*\d{1,2}\s*시(?:\s*\d{1,2}\s*분)?(?:\s*\d{1,2}\s*초)?|"
        r"\d{1,2}[./-]\d{1,2}\s+\d{1,2}:\d{2}(?::\d{2})?)"
    )
    m_pay_dt = re.search(
        rf"(?:결제\s*일시|승인\s*일시|거래\s*일시|취소\s*일시|환불\s*일시|결제\s*시각|승인\s*시각|결제\s*시간|승인\s*시간|결제일|승인일|결제|승인|취소|환불)\s*[:：]?\s*({dt_body})",
        full_text,
        re.IGNORECASE,
    )
    if m_pay_dt:
        parsed = _parse_single_datetime_match(m_pay_dt.group(1), now_kst)
        if parsed:
            return parsed[0], parsed[1], "message"

    skip_dt_prefixes = ("주문", "배송", "예약", "발급", "만료", "기한", "예상", "예정")
    for m in re.finditer(dt_body, full_text, re.IGNORECASE):
        prefix = _local_prefix(full_text, m.start(), 10)
        if any(p in prefix for p in skip_dt_prefixes):
            continue
        parsed = _parse_single_datetime_match(m.group(0), now_kst)
        if parsed:
            return parsed[0], parsed[1], "message"

    return now_kst.strftime("%Y-%m-%d"), now_kst.strftime("%H:%M:%S"), fallback_src


def _clean_merchant_text(raw: str) -> str:
    cleaned = TRAILING_STATEMENT_GUIDANCE_RE.sub(" ", raw)
    cleaned = UI_CTA_NOISE_RE.sub(" ", cleaned)
    cleaned = INLINE_CASH_RECEIPT_NOTE_RE.sub(" ", cleaned)
    cleaned = FUTURE_PROMO_CLAUSE_RE.sub(" ", cleaned)
    cleaned = _strip_cancel_guidance(cleaned)
    cleaned = re.sub(r"\[[^\]]*\]", " ", cleaned)
    cleaned = re.sub(r"카드\s*(?:번호\s*)?(?:끝자리\s*)?\(?\*{0,4}\d{3,4}\)?", " ", cleaned)
    cleaned = re.sub(
        r"\((?:\*{0,4}\d{3,4}|일시불|할부|무이자\s*할부|\d+개월(?:\s*무이자)?(?:\s*할부)?|체크|신용|해외|승인|취소|부분취소|부분환불|환불|쿠폰\s*적용[^)]*|할인[^)]*|소득\s*공제|지출\s*증빙|USD|EUR|JPY|GBP|CNY)\)",
        " ",
        cleaned,
        flags=re.IGNORECASE,
    )
    # (주)·㈜ 같은 법인 표기는 괄호를 지우기 전에 통째로 없앤다. (괄호만 지우면 '주'가 가맹점명에 남음)
    cleaned = re.sub(r"\(\s*(?:주|유|사)\s*\)|[㈜㈲]", " ", cleaned)
    # 은행 출금 알림의 가려진 계좌번호(예: 368101-**-***445)
    # 가림표(*)가 있는 번호만 지운다. (2026-12-04 같은 날짜는 건드리지 않음)
    cleaned = re.sub(r"(?=[\d*\-\s]*\*)\d{2,6}\s*-\s*[\d*]{1,6}\s*-\s*[\d*]{2,8}", " ", cleaned)
    # '체크카드출금 300'처럼 '원' 없이 붙은 출금·입금 금액
    cleaned = re.sub(r"(?:체크카드\s*)?(?:출금|입금)\s*[0-9][0-9,]*", " ", cleaned)
    cleaned = cleaned.replace("(", " ").replace(")", " ")
    cleaned = re.sub(
        r"(?:회원명|회원|고객명|성명|주문자|구매자|카드\s*끝자리|카드\s*번호|끝자리|결제\s*채널|구매\s*채널|결제\s*수단|결제\s*계좌|보유\s*포인트|적립\s*예정|현금\s*영수증)\s*[:：]?\s*[^\n/|·,]+",
        " ",
        cleaned,
        flags=re.IGNORECASE,
    )
    cleaned = re.sub(r"(?:20\d{2}[./-])?\d{1,2}[./-]\d{1,2}\s*\d{1,2}:\d{2}(?::\d{2})?", " ", cleaned)
    cleaned = re.sub(
        r"(?:20\d{2}\s*년\s*)?\d{1,2}\s*월\s*\d{1,2}\s*일(?:\s*\([월화수목금토일]\))?\s*(?:오전|오후|낮|밤|새벽|저녁|AM|PM)?\s*\d{1,2}\s*시(?:\s*\d{1,2}\s*분)?(?:\s*\d{1,2}\s*초)?",
        " ",
        cleaned,
        flags=re.IGNORECASE,
    )
    cleaned = re.sub(
        r"(?:원\s*거래\s*승인\s*번호|원\s*승인\s*번호|취소\s*승인\s*번호|환불\s*승인\s*번호|"
        r"취소\s*번호|환불\s*번호|승인\s*번호|주문\s*번호|거래\s*번호|결제\s*번호|"
        r"(?:order|cancel|refund)\s*(?:no\.?|id|#))\s*[:：#]?\s*[A-Za-z0-9\-*]+",
        " ",
        cleaned,
        flags=re.IGNORECASE,
    )
    cleaned = re.sub(
        r"(?:잔액|잔여|누적|누계|할인|쿠폰|적립|포인트|한도|충전\s*금액)\s*[:：]?\s*-?\s*(?:₩|KRW\s*)?[0-9,]+\s*(?:원|P)?",
        " ",
        cleaned,
        flags=re.IGNORECASE,
    )
    cleaned = re.sub(r"-?\s*(?:₩|KRW\s*)?[0-9,]+\s*(?:원|KRW|P)\s*(?:할인|쿠폰|적립|이|가)?", " ", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"(?:₩|KRW)\s*-?\s*[0-9,]+", " ", cleaned, flags=re.IGNORECASE)
    cleaned = FOREIGN_CURRENCY_PREFIX_RE.sub(" ", cleaned)
    cleaned = FOREIGN_CURRENCY_SUFFIX_RE.sub(" ", cleaned)
    cleaned = re.sub(r"(?:삼성|신한|국민|KB|현대|롯데|하나|우리|농협|NH|비씨|BC|씨티)\s*\d{2,4}\s*(?:승인|취소)?", " ", cleaned)
    cleaned = re.sub(r"[가-힣]\*[가-힣](?:님)?", " ", cleaned)
    cleaned = re.sub(r"(?:^|\s)[가-힣]{2,4}님(?=\s|$)", " ", cleaned)
    cleaned = re.sub(r"\*{2,4}\d{2,4}|\d{2,4}\*{2,4}", " ", cleaned)
    cleaned = re.sub(r"(?<![A-Za-z0-9가-힣])\d{4}(?![A-Za-z0-9가-힣])", " ", cleaned)
    cleaned = re.sub(r"\d+\s*개월", " ", cleaned)
    for token in MERCHANT_NOISE_TOKENS:
        cleaned = cleaned.replace(token, " ")
    cleaned = re.sub(r"[|⎸·:/.\-_]+", " ", cleaned)
    cleaned = re.sub(r"(?:에서|으로|로)(?=\s|$)", " ", cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    return cleaned


# 여러 줄로 오는 카드 승인 문자에서 가맹점이 아닌 줄(카드 이름·가린 이름·금액·날짜·누적액)을 알아보는 규칙
_SMS_SKIP_LINE_RE = re.compile(
    r"^\[?\s*(?:web|국외|국제)\s*발신\s*\]?$"
    r"|카드|체크|승인|취소|은행|뱅크"
    r"|^[가-힣]\*[가-힣*]{0,3}\s*(?:님)?$"
    r"|[0-9,]+\s*원"
    r"|\d{1,2}\s*[/.\-]\s*\d{1,2}|\d{1,2}\s*:\s*\d{2}"
    r"|누적|잔액|한도|일시불|할부",
    re.IGNORECASE,
)


def _merchant_from_card_sms_lines(body: str) -> str:
    """'[Web발신]/NH카드3*1*승인/장*혁/5,000원 일시불/12/11 19:30/GS25 홍대점/총누적…'처럼
    한 줄에 하나씩 오는 카드 문자에서 가맹점 줄만 골라낸다. 모양이 다르면 빈 글자를 돌려준다."""
    lines = [ln.strip() for ln in (body or "").splitlines() if ln.strip()]
    if len(lines) < 4:
        return ""
    if not any(re.search(r"[0-9,]+\s*원", ln) for ln in lines):
        return ""
    if not any(re.search(r"(?:카드|체크)[^\n]{0,12}(?:승인|취소)|승인", ln) for ln in lines):
        return ""
    for ln in lines:
        if _SMS_SKIP_LINE_RE.search(ln):
            continue
        cand = _clean_merchant_text(ln)
        if len(cand) >= 2 and cand.lower() not in GENERIC_TITLE_MERCHANTS:
            return cand[:35]
    return ""


# 결제대행(간편결제) 이름. 카드 문자·카드앱 알림에 가게 이름 대신 이 이름만 찍히는 경우가 있다. (2026-12-13 추가)
PAY_GATEWAY_MERCHANT_NAMES = (
    ("네이버페이", ("네이버페이", "naverpay", "naver pay", "네이버파이낸셜", "naver financial")),
    ("카카오페이", ("카카오페이", "kakaopay", "kakao pay")),
    ("토스페이", ("토스페이", "tosspay", "toss pay")),
    ("페이코", ("페이코", "payco")),
    ("쿠페이", ("쿠페이", "coupay")),
)


def _is_placeholder_merchant(merchant: str, fallback_app: str = "") -> bool:
    """가맹점 칸에 들어간 값이 실제 가게 이름이 아닌지: 발신번호(숫자만)·앱 이름·'결제' 같은 일반 단어."""
    m = str(merchant or "").strip()
    digits_only = re.sub(r"[^0-9A-Za-z가-힣]", "", m)
    return (not digits_only) or digits_only.isdigit() or m.lower() in GENERIC_TITLE_MERCHANTS or (
        bool(fallback_app) and m.lower() == fallback_app.lower()
    )


def fix_placeholder_merchant(merchant: str, text: str, fallback_app: str = "") -> str:
    """가맹점이 발신번호·앱 이름으로 잡혔을 때, 본문에 결제대행 이름(네이버페이 등)이 있으면 그 이름으로 바꾼다.
    (예: 카드 문자 '…/네이버페이/…' → 가맹점 '15881688' 대신 '네이버페이')"""
    if not _is_placeholder_merchant(merchant, fallback_app):
        return merchant
    low = str(text or "").lower()
    for name, aliases in PAY_GATEWAY_MERCHANT_NAMES:
        if any(a in low for a in aliases):
            return name
    return merchant


def _extract_merchant(title: str, body: str, fallback_app: str) -> str:
    # 본문에서 가게 이름을 고른 뒤, 발신번호·앱 이름만 남았으면 결제대행 이름으로 바꾼다. (제목은 앱 이름일 수 있어 본문만 본다)
    return fix_placeholder_merchant(_extract_merchant_base(title, body, fallback_app), body, fallback_app)


def _extract_merchant_base(title: str, body: str, fallback_app: str) -> str:
    m_label = re.search(
        r"(?:구매처|가맹점명|가맹점|사용처|이용처|결제처|상호명|상호|판매처|매장명|점포명)\s*[:：]\s*([^\n]+)",
        body,
    )
    if m_label:
        val = m_label.group(1).strip()
        val = re.split(
            r"\s*(?:/|\||·|,)\s*|\s+(?:회원명|회원|고객명|성명|주문자|구매자|카드\s*끝자리|카드\s*번호|끝자리|결제\s*채널|구매\s*채널|결제\s*수단|승인\s*번호|주문\s*번호|취소\s*번호|결제\s*금액|결제\s*취소|충전\s*금액|결제\s*일시|주문\s*일시|일시|상품명|현금\s*영수증)\s*[:：]?",
            val,
            maxsplit=1,
        )[0].strip()
        val = re.sub(r"\s+[가-힣]\*[가-힣](?:님)?(?:\s+.*)?$", "", val).strip()
        val = re.sub(r"\s+(?:카드\s*)?\(?\*{0,4}\d{4}\)?$", "", val).strip()
        val = re.sub(r"^[|·:/.\-_]+|[|·:/.\-_]+$", "", val).strip()
        if len(val) >= 2:
            return val[:35]

    m_at = re.search(
        r"([가-힣A-Za-z0-9&\-\*\s○●□■△▲◇◆ㅇㅁ]{2,24})에서\s+(?:[0-9,]+\s*(?:원|포인트)|토스|카카오|카드|결제|자동\s*결제|사용|승인)",
        body,
    )
    if m_at:
        cand = _clean_merchant_text(m_at.group(1))
        if len(cand) >= 2 and cand.lower() not in GENERIC_TITLE_MERCHANTS and not any(t in cand for t in ("카드", "은행", "페이")):
            return cand[:35]

    sms_line = _merchant_from_card_sms_lines(body)
    if sms_line:
        return sms_line

    cleaned_body = _clean_merchant_text(body)
    if len(cleaned_body) >= 2 and cleaned_body.lower() not in GENERIC_TITLE_MERCHANTS:
        return cleaned_body[:35]

    cleaned_title = _clean_merchant_text(title)
    if len(cleaned_title) >= 2 and cleaned_title.lower() not in GENERIC_TITLE_MERCHANTS:
        return cleaned_title[:35]

    if len(cleaned_body) >= 2:
        return cleaned_body[:35]
    return title[:35] or fallback_app


def _detect_pay_method(full_text: str, pkg_default: str) -> str:
    probe = FUTURE_PROMO_CLAUSE_RE.sub(" ", full_text)
    probe = _strip_cancel_guidance(probe)
    probe = AD_FOOTER_RE.sub(" ", probe)

    if re.search(r"(?:무이자\s*할부|\d+\s*개월\s*(?:무이자\s*)?할부|할부\s*\d+\s*개월|\(할부\)|카드\s*할부|할부\s*(?:승인|결제))", probe):
        return "카드 할부"
    if re.search(r"(?:후불\s*결제|후불\s*교통|나중\s*결제)", probe):
        return "후불결제"
    if re.search(
        r"(?:체크\s*카드|국민\s*체크|신한\s*체크|우리\s*체크|하나\s*체크|농협\s*체크|기업\s*체크|토스\s*체크|카카오\s*체크|체크\s*(?:승인|결제|출금)|\(체크\))",
        probe,
    ):
        return "체크카드"
    if re.search(r"(?:카카오페이\s*머니|네이버페이\s*머니|네이버페이\s*포인트|토스페이\s*머니|페이코\s*포인트|제로페이)", probe):
        return "간편결제"
    if re.search(r"(?:가상\s*계좌|계좌\s*입금)", probe):
        return "계좌이체"
    if re.search(r"(?:신용\s*카드|일시불)", probe):
        return "신용카드 일시불"
    if any(k in probe for k in ("카카오페이", "네이버페이", "토스페이", "삼성페이", "삼성월렛", "삼성 월렛", "애플페이", "페이코", "간편결제")):
        return "간편결제"
    if "현금" in probe:
        return "현금"
    return pkg_default


def _kw_match(kw: str, target: str) -> bool:
    if kw.isascii() and len(kw) <= 3:
        return bool(re.search(rf"(?<![a-z0-9]){re.escape(kw)}(?![a-z0-9])", target))
    return kw in target


def _has_real_branch_name(merchant: str) -> bool:
    m = re.search(r"([가-힣0-9○●□■△▲◇◆ㅇㅁ\*]+점)(?:\s|$)", merchant)
    if not m:
        return False
    token = m.group(1)
    return not any(token.endswith(w) for w in NON_BRANCH_WORDS)


def _detect_explicit_channel(full_text: str) -> str | None:
    if re.search(
        r"(?:결제\s*채널|구매\s*채널|거래\s*채널|이용\s*채널|결제\s*구분|거래\s*구분|채널)\s*[:：]\s*(?:온라인|비대면|웹|앱|모바일|인터넷)",
        full_text,
        re.IGNORECASE,
    ) or re.search(r"(?:온라인\s*(?:결제|구매|주문|몰|스토어)|비대면\s*결제)", full_text, re.IGNORECASE):
        return "예"
    if re.search(
        r"(?:결제\s*채널|구매\s*채널|거래\s*채널|이용\s*채널|결제\s*구분|거래\s*구분|채널)\s*[:：]\s*(?:오프라인|대면|매장|현장|오프)",
        full_text,
        re.IGNORECASE,
    ) or re.search(r"(?:오프라인\s*(?:결제|구매|매장)|현장\s*결제|매장\s*결제|대면\s*결제)", full_text, re.IGNORECASE):
        return "아니오"
    return None


def _has_known_brand(merchant: str) -> bool:
    """CATEGORY_RULES에 있는 가게 이름(편의점·카페 등)이 가맹점에 들어 있는지."""
    low = str(merchant or "").lower()
    return any(_kw_match(k, low) for keywords, _ in CATEGORY_RULES for k in keywords)


# 결제 알림 끝에 붙는 혜택·적립 안내 줄('SSG 포인트 적립', '편의점 혜택 보기' 등). 가맹점·분류를 정할 때는 보지 않는다. (2026-12-13 추가)
_BENEFIT_LINE_RE = re.compile(r"적립|혜택|이벤트|쿠폰|이용해\s*보세요|받아\s*(?:보세요|가세요)")
_PAYMENT_LINE_RE = re.compile(r"결제|승인|출금|취소|환불|일시불|할부|주문|구매|가맹점|상호|매장|사용처|이용처|판매처|상품|채널")


def _drop_benefit_lines(text: str) -> str:
    lines = str(text or "").split("\n")
    kept = lines[:1] + [x for x in lines[1:] if not _BENEFIT_LINE_RE.search(x) or _PAYMENT_LINE_RE.search(x)]
    return "\n".join(kept)


def _detect_category_and_online(merchant: str, full_text: str, package_name: str = "") -> tuple[str, str]:
    full_text = _drop_benefit_lines(full_text)
    explicit_online = _detect_explicit_channel(full_text)
    has_branch = _has_real_branch_name(merchant)

    def _pick_online(default_flag: str, force_delivery_online: bool = False) -> str:
        if explicit_online is not None:
            return explicit_online
        if force_delivery_online:
            return "예"
        return "아니오" if has_branch else default_flag

    # 병원·미용실·멤버십 등은 결제 앱 이름(쿠페이·네이버페이 등)이나 안내 문구에 끌려 쇼핑으로 가지 않게 먼저 확인한다.
    other = _match_non_shopping(merchant)
    combined_low = merchant.lower() if other is not None else f"{merchant} {full_text}".lower()
    if any(_kw_match(k, combined_low) for k in QUICK_MART_KEYWORDS) or any(
        _kw_match(k, combined_low) for k in HOUSEHOLD_ITEM_KEYWORDS
    ):
        return "생활/마트", _pick_online("예")

    m_lower = merchant.lower()
    for keywords, (cat, online_flag) in CATEGORY_RULES:
        if any(_kw_match(k, m_lower) for k in keywords):
            if cat == "쇼핑" and other is not None:
                break
            if any(d in m_lower for d in DELIVERY_APP_KEYWORDS):
                return "외식", _pick_online("예", force_delivery_online=True)
            return cat, _pick_online(online_flag)

    if other is not None:
        return other[0], _pick_online(other[1])

    f_lower = full_text.lower()
    for keywords, (cat, online_flag) in CATEGORY_RULES:
        if any(_kw_match(k, f_lower) for k in keywords):
            if any(d in f_lower for d in DELIVERY_APP_KEYWORDS):
                return "외식", _pick_online("예", force_delivery_online=True)
            return cat, _pick_online(online_flag)

    # 네이버페이 결제(앱 알림이거나, 카드 문자에 '네이버페이'로 찍힘)인데 위 규칙에 안 걸린 경우 → 온라인 쇼핑
    # 단, 은행 '출금 … 네이버페이'처럼 결제·승인 말이 없는 알림은 페이머니 충전일 수 있어 그대로 둔다(계좌이체 확인으로 넘어감).
    is_naverpay = package_name in NAVERPAY_PACKAGES or any(_kw_match(k, f_lower) for k in NAVERPAY_KEYWORDS)
    has_purchase_word = bool(re.search(r"결제|승인|일시불|할부|구매|주문", f_lower))
    if is_naverpay and has_purchase_word and not NAVERPAY_OFFLINE_RE.search(f_lower) and explicit_online != "아니오":
        return "쇼핑", _pick_online("예")

    return "미상", _pick_online("모름")


def _has_payment_signal(full_text: str, channel_type: str, is_cancel_or_refund: bool) -> bool:
    if is_cancel_or_refund:
        return True
    probe = full_text.replace("미결제", "")
    if re.search(
        r"(?:결제|승인|일시불|할부|체크\s*카드|신용\s*카드|카드\s*출금|구매\s*완료|결제\s*완료|자동\s*결제|취소|환불|부분\s*취소|부분\s*환불|매출\s*취소)",
        probe,
    ):
        return True
    if re.search(r"(?:(?:카드|체크|일시불|할부)\s*사용|사용\s*금액|(?:(?<!포인트\s)(?<!쿠폰\s)(?<!데이터\s)[0-9,]+\s*원\s*사용))", probe):
        return True
    if channel_type == "card_bank" and re.search(r"(?:^|\s)출금\s*[0-9,]+\s*원|[0-9,]+\s*원\s*출금", probe):
        return True
    return False


def _is_trusted_kakaotalk_channel(title: str, body: str, is_official_channel: bool | None = None) -> bool:
    if is_official_channel is False:
        return False
    if is_official_channel is True:
        return not any(c in body for c in CHAT_STYLE_PATTERNS)
    t_norm = re.sub(r"\s+", " ", (title or "").strip()).lower()
    if not t_norm:
        return False
    if any(c in body for c in CHAT_STYLE_PATTERNS):
        return False
    if t_norm in OFFICIAL_KAKAOTALK_EXACT_TITLES or "알림톡" in t_norm:
        return True
    return False


def _is_trusted_sms_sender(title: str, full_text: str) -> bool:
    t = (title or "").strip()
    t_low = t.lower()
    f_low = full_text.lower()
    digits = re.sub(r"[^0-9]", "", t)
    if digits.startswith("010") and len(digits) >= 10:
        return False
    has_issuer_in_text = any(k in f_low for k in TRUSTED_FINANCE_ISSUER_KEYWORDS) or bool(
        re.search(r"(?:삼성|신한|국민|kb|현대|롯데|하나|우리|농협|nh|비씨|bc|씨티|전북|jb)\s*\d{2,4}", f_low)
    ) or (
        # 은행 입출금 문자(예: "[Web발신] 농협 출금1원 …")도 은행이 보낸 문자로 본다.
        bool(BANK_NAME_RE.search(f_low)) and bool(re.search(r"출금|이체|송금|입금|인출|승인|결제", f_low))
    )
    if not has_issuer_in_text:
        return False
    if not t:
        return True
    if digits and len(digits) >= 4 and re.fullmatch(r"[0-9\-\s()]+", t):
        return True
    if any(k in t_low for k in TRUSTED_FINANCE_ISSUER_KEYWORDS) or any(
        k in t_low for k in ("카드", "은행", "페이", "뱅크", "web발신", "알림")
    ) or BANK_NAME_RE.fullmatch(t_low.replace(" ", "")):  # 발신자 이름이 '농협'·'수협'처럼 은행 이름뿐인 경우
        return True
    return False


def classify_and_parse_notification(
    package_name: str,
    title: str,
    body: str,
    posted_at_ms: int | None = None,
    notification_key: str = "",
    is_group_summary: bool = False,
    is_official_channel: bool | None = None,
) -> tuple[dict | None, str | None]:
    package_name = str(package_name or "").strip()
    title = str(title or "").strip()
    body = str(body or "").strip()
    notification_key = str(notification_key or "").strip()
    safe_posted_ms = sanitize_posted_at_ms(posted_at_ms)

    if is_group_summary:
        return None, "묶음·요약 알림(그룹 요약)"

    full_text = f"{title}\n{body}".strip()
    if not full_text:
        return None, "빈 알림"

    if any(re.search(pat, full_text, re.IGNORECASE) for pat in SELF_ALERT_PATTERNS):
        return None, "자체 과소비 경고 알림(소비 제외)"

    pkg_info = _lookup_finance_package(package_name)
    if not pkg_info:
        return None, "금융·결제 앱 아님"
    fallback_app, default_pay_method, channel_type = pkg_info

    if any(re.search(pat, full_text, re.IGNORECASE) for pat in SMISHING_PATTERNS):
        return None, "사칭·출처 불명 문자(확인 필요)"

    # R16: 해외이의제기 반송·취소 등 이의제기 행정 안내 최우선 차단
    if any(re.search(pat, full_text, re.IGNORECASE) for pat in DISPUTE_NOTICE_PATTERNS):
        return None, "이의제기·반송 안내(소비·환불 제외)"

    if any(re.search(pat, full_text, re.IGNORECASE) for pat in CARD_SUSPENSION_PATTERNS):
        return None, "카드 사용중지·이용정지 안내(소비 제외)"

    if any(re.search(pat, full_text, re.IGNORECASE) for pat in GIFT_RECEIVED_PATTERNS):
        return None, "상품권·선물 도착 알림(소비 제외)"

    if any(re.search(pat, full_text, re.IGNORECASE) for pat in BENEFIT_OR_PUBLIC_REFUND_PATTERNS):
        return None, "혜택·세금·공단 환급·정산 알림(소비 제외)"

    if any(re.search(pat, full_text, re.IGNORECASE) for pat in SUMMARY_REPORT_PATTERNS):
        return None, "묶음·요약 알림(개별 거래 아님)"

    if any(re.search(pat, full_text, re.IGNORECASE) for pat in INVESTMENT_PATTERNS):
        return None, "주식·투자 체결·시세 안내(소비 제외)"

    if any(re.search(pat, full_text, re.IGNORECASE) for pat in LOAN_PATTERNS):
        return None, "대출·현금서비스(소비 제외)"

    if any(re.search(pat, full_text, re.IGNORECASE) for pat in SUBSCRIPTION_OR_UNPAID_RESERVATION_CANCEL_PATTERNS):
        return None, "구독 해지·미결제 예약 만료(기존 지출 유지)"

    if any(re.search(pat, full_text, re.IGNORECASE) for pat in PAYMENT_REJECTED_PATTERNS):
        return None, "승인 거절·차단·재결제 권고(소비 제외)"

    # R26: 세무영수증·현금영수증 취소/합계는 상시 제외, 결제 완료 본문에 붙은 '현금영수증 발행' 문구는 정상 결제 유지
    if any(re.search(pat, full_text, re.IGNORECASE) for pat in STANDALONE_TAX_RECEIPT_ALWAYS_PATTERNS):
        return None, "세무·현금영수증 발행취소·합계 안내(소비 제외)"

    has_payment_completion = bool(
        re.search(
            r"(?:결제\s*완료|결제가\s*완료|결제되었습니다|결제했어요|결제됐어요|자동\s*결제|승인\s*완료|카드\s*승인|"
            r"(?:카카오페이|네이버페이|토스페이)\s*머니\s*(?:결제|자동\s*결제)|"
            r"(?:결제|승인)\s*(?:금액\s*[:：]?\s*)?[0-9,]+\s*원|"
            r"[0-9,]+\s*원\s*(?:일시불|할부|결제|승인))",
            full_text,
        )
    )
    if any(re.search(pat, full_text, re.IGNORECASE) for pat in STANDALONE_CASH_RECEIPT_PATTERNS) and not has_payment_completion:
        return None, "단독 현금영수증 발급 안내(소비 제외)"

    if any(re.search(pat, full_text, re.IGNORECASE) for pat in BILL_OR_RECEIPT_NON_NEW_PATTERNS):
        return None, "청구서·후불교통 정산·동의 요청(소비 제외)"

    text_for_billing = TRAILING_STATEMENT_GUIDANCE_RE.sub(" ", full_text).strip()
    if any(re.search(pat, text_for_billing, re.IGNORECASE) for pat in BILLING_ARREARS_PATTERNS):
        return None, "미결제·연체·명세서 안내(소비 제외)"

    if any(re.search(pat, full_text, re.IGNORECASE) for pat in PREAUTH_PATTERNS):
        return None, "임시·선승인(확정 소비 아님)"

    if any(re.search(pat, full_text, re.IGNORECASE) for pat in SELLER_NOTICE_PATTERNS):
        return None, "판매자 주문·정산 알림(본인 소비 제외)"

    if any(re.search(pat, full_text, re.IGNORECASE) for pat in NON_PERSONAL_SPEND_PATTERNS):
        return None, "비개인·공용·가족카드 거래(확인 필요)"

    if any(re.search(pat, full_text, re.IGNORECASE) for pat in NON_KRW_CURRENCY_PATTERNS):
        return None, "비원화·무료 재화(소비 제외)"

    if any(re.search(pat, full_text, re.IGNORECASE) for pat in TELECOM_PLAN_PATTERNS):
        if not re.search(r"(?:승인|일시불|할부|결제\s*완료|결제되었습니다)", full_text):
            return None, "통신·요금제 안내(소비 제외)"

    # R14 & C18: 외화 전용 해외 승인(USD 1.87, 39.99(USD) 등, 원화 결제액 없음 — 누적·잔액 원화 표기가 함께 있어도 정상 인식)
    foreign_pair = extract_foreign_amount(full_text)
    has_krw_tx_amount = (extract_amount_krw(full_text, is_cancel_context=False) is not None) if foreign_pair else False
    if (
        foreign_pair
        and not has_krw_tx_amount
        and not any(k in full_text for k in NON_PAYMENT_KEYWORDS)
        and re.search(r"(?:해외|승인|결제|일시불|할부|사용|이용|출금)", full_text)
    ):
        fx_intent = classify_cancel_intent(full_text)
        if fx_intent == "cancel_failed":
            return None, "취소·환불 실패·미완료·거절·철회(지출 유지)"
        if fx_intent == "refund_requested":
            return None, "환불·취소 요청 접수·진행·예정(실제 취소 전, 지출 유지)"
        if fx_intent == "approved":
            cur_code, cur_amt = foreign_pair
            pay_date, pay_time, time_src = _extract_datetime_kst(full_text, safe_posted_ms)
            merchant = _extract_merchant(title, body, fallback_app)
            return {
                "is_foreign_only": True,
                "foreign_currency": cur_code,
                "foreign_amount": cur_amt,
                "pay_date": pay_date,
                "pay_time": pay_time,
                "time_source": time_src,
                "merchant": merchant,
                "source": f"notification:{package_name}",
                "package_name": package_name,
                "notif_title": title,
                "notif_body": body,
                "raw_snippet": full_text[:200],
                "posted_at_ms": safe_posted_ms,
                "notification_key": notification_key,
            }, None

    if channel_type == "chat_or_pay":
        if not _is_trusted_kakaotalk_channel(title, body, is_official_channel=is_official_channel):
            return None, "일반 채팅·미확인 대화방(소비 제외)"

    stripped_full_text = INLINE_CASH_RECEIPT_NOTE_RE.sub(" ", TRAILING_STATEMENT_GUIDANCE_RE.sub(" ", full_text)).strip()
    stripped_body = INLINE_CASH_RECEIPT_NOTE_RE.sub(" ", TRAILING_STATEMENT_GUIDANCE_RE.sub(" ", body)).strip()

    has_strong_approval = bool(
        re.search(
            r"(?:승인\s*[0-9,]+\s*원|[0-9,]+\s*원\s*(?:\(일시불\)|\(할부\)|일시불|할부|승인|결제\s*완료|자동\s*결제)|결제\s*완료|결제되었습니다|결제했어요|자동\s*결제|승인\s*번호)",
            stripped_full_text,
        )
    )
    cleaned_full_text = AD_FOOTER_RE.sub("", stripped_full_text).strip() if has_strong_approval else stripped_full_text
    cleaned_body = AD_FOOTER_RE.sub("", stripped_body).strip() if has_strong_approval else stripped_body

    if not has_strong_approval and (
        "(광고)" in cleaned_full_text
        or "[광고]" in cleaned_full_text
        or any(re.search(pat, cleaned_full_text, re.IGNORECASE) for pat in PROMO_CONDITION_AD_PATTERNS)
    ):
        return None, "광고·혜택 조건 안내(소비 제외)"

    if any(k in cleaned_full_text for k in NON_PAYMENT_KEYWORDS):
        return None, "비결제 알림(실패·요청·광고·인증·입금)"

    cancel_intent = classify_cancel_intent(cleaned_full_text)
    if cancel_intent == "cancel_failed":
        return None, "취소·환불 실패·미완료·거절·철회(지출 유지)"
    if cancel_intent == "refund_requested":
        return None, "환불·취소 요청 접수·진행·예정(실제 취소 전, 지출 유지)"

    is_cancel_or_refund = (cancel_intent == "actual_cancel")
    is_virtual_account_paid = bool(VIRTUAL_ACCOUNT_PAYMENT_DONE_RE.search(cleaned_full_text))
    if any(k in cleaned_full_text for k in DEPOSIT_ONLY_KEYWORDS) and not is_cancel_or_refund and not is_virtual_account_paid:
        return None, "입금 알림(소비 제외)"

    if any(k in cleaned_full_text for k in TRANSFER_KEYWORDS) and not any(
        k in cleaned_full_text for k in ("카드", "결제", "환불", "취소")
    ):
        return None, "계좌이체·송금 알림(소비 제외)"

    if channel_type == "sms" and not _is_trusted_sms_sender(title, cleaned_full_text):
        return None, "출처 불명·개인 문자(확인 필요)"

    if not _has_payment_signal(cleaned_full_text, channel_type, is_cancel_or_refund):
        return None, "결제 신호 키워드 없음"

    has_malformed_amount = bool(MALFORMED_KRW_AMOUNT_RE.search(cleaned_full_text))
    cumulative_cancel_amount = extract_cumulative_cancel_krw(cleaned_full_text) if is_cancel_or_refund else None
    amount = extract_amount_krw(cleaned_full_text, is_cancel_context=is_cancel_or_refund)

    pay_date, pay_time, time_source = _extract_datetime_kst(cleaned_full_text, safe_posted_ms)
    merchant = _extract_merchant(title, _drop_benefit_lines(cleaned_body), fallback_app)
    approval_no = _extract_approval_no(cleaned_full_text)
    cancel_no = _extract_cancel_no(cleaned_full_text)
    order_no = _extract_order_no(cleaned_full_text)
    pay_method = _detect_pay_method(cleaned_full_text, default_pay_method)
    category, is_online = _detect_category_and_online(merchant, cleaned_full_text, package_name)
    probe_for_partial = _strip_cancel_guidance(cleaned_full_text)
    is_partial_refund = is_cancel_or_refund and any(k in probe_for_partial for k in PARTIAL_REFUND_KEYWORDS)

    # FL06: 부분취소 완료 + 취소금액 미표시(또는 원승인금액만 존재)인 경우만 0원 '확인 대기' 생성
    if (
        is_cancel_or_refund
        and amount is None
        and cumulative_cancel_amount is None
        and (
            bool(CANCEL_AMOUNT_MISSING_RE.search(cleaned_full_text))
            or (is_partial_refund and bool(ORIGINAL_AMOUNT_LABEL_RE.search(cleaned_full_text)))
        )
    ):
        return {
            "pay_date": pay_date,
            "pay_time": pay_time,
            "time_source": time_source,
            "is_online": is_online,
            "category": category,
            "pay_method": pay_method,
            "promo_level": None,
            "note": "none",
            "amount": 0,
            "cumulative_cancel_amount": None,
            "amount_missing_review": True,
            "merchant": merchant,
            "item_name": f"{title}: {cleaned_body}"[:80],
            "source": f"notification:{package_name}",
            "package_name": package_name,
            "notif_title": title,
            "notif_body": body,
            "gmail_msg_id": None,
            "is_excluded": 0,
            "raw_snippet": cleaned_full_text[:200],
            "tx_status": "partially_refunded" if is_partial_refund else "canceled",
            "canceled_amount": 0,
            "approval_no": approval_no,
            "cancel_no": cancel_no,
            "order_no": order_no,
            "event_intent": cancel_intent,
            "is_cancel_event": True,
            "is_partial_refund": is_partial_refund,
            "posted_at_ms": safe_posted_ms,
            "notification_key": notification_key,
        }, None

    if amount is None and cumulative_cancel_amount is None:
        if has_malformed_amount:
            return None, "금액 표기 오류(확인 필요)"
        return None, "금액 미검출"

    if (
        channel_type == "card_bank"
        and not is_cancel_or_refund
        and not re.search(r"(?:결제|승인|일시불|할부|체크\s*카드|신용\s*카드|카드\s*출금|구매)", cleaned_full_text)
        # 이름만으로 분류한 곳(병원·보험료·횟집 등)도 은행 출금이면 예전처럼 지출인지 물어본다
        and (category == "미상" or (non_shopping_category(merchant) == category and not _has_known_brand(merchant)))
    ):
        return None, "일반 계좌 출금(구매 근거 미확인)"

    return {
        "pay_date": pay_date,
        "pay_time": pay_time,
        "time_source": time_source,
        "is_online": is_online,
        "category": category,
        "pay_method": pay_method,
        "promo_level": None,
        "note": "none",
        "amount": amount if amount is not None else 0,
        "cumulative_cancel_amount": cumulative_cancel_amount,
        "amount_missing_review": False,
        "merchant": merchant,
        "item_name": f"{title}: {cleaned_body}"[:80],
        "source": f"notification:{package_name}",
        "package_name": package_name,
        "notif_title": title,
        "notif_body": body,
        "gmail_msg_id": None,
        "is_excluded": 0,
        "raw_snippet": cleaned_full_text[:200],
        "tx_status": "partially_refunded" if is_partial_refund else ("canceled" if is_cancel_or_refund else "approved"),
        "canceled_amount": (amount if amount is not None else 0) if is_cancel_or_refund else 0,
        "approval_no": approval_no,
        "cancel_no": cancel_no,
        "order_no": order_no,
        "event_intent": cancel_intent,
        "is_cancel_event": is_cancel_or_refund,
        "is_partial_refund": is_partial_refund,
        "posted_at_ms": safe_posted_ms,
        "notification_key": notification_key,
    }, None

# ── 계좌이체·송금: 소비인지 사용자가 고르도록 '확인 필요'로 보관 ─────────────
# 이체는 저축·카드값·빌려준 돈일 수도, 중고거래·개인 가게 결제일 수도 있어 자동으로 지출에 넣지 않는다.
TRANSFER_HOLD_REASONS = (
    "계좌이체·송금 알림(소비 제외)",
    "일반 계좌 출금(구매 근거 미확인)",
    "결제 신호 키워드 없음",
)
OUTGOING_TRANSFER_RE = re.compile(
    r"출금|이체|송금|보냈어요|보냈습니다|보냈음|현금\s*인출|ATM", re.IGNORECASE
)
INCOMING_TRANSFER_RE = re.compile(
    r"입금|받았|송금\s*받|님이\s*[^\n]{0,30}보냈|님으로부터|에게서\s*[^\n]{0,20}(?:보냈|받)"
)
# 카드값·대출 상환·자기 계좌 이동 등 확실히 소비가 아닌 출금은 보관하지 않는다.
NON_SPEND_TRANSFER_RE = re.compile(
    r"카드\s*(?:대금|값|결제\s*대금)|결제\s*대금|대출\s*(?:이자|상환|원리금)|적금|예금\s*(?:가입|납입)|"
    r"청약|펀드|증권|투자|자동\s*이체\s*예정|출금\s*예정|내\s*계좌|본인\s*계좌|저금통|세이프박스|모임\s*통장"
)
_TRANSFER_BARE_AMOUNT_RE = re.compile(r"(?:출금|이체|송금)\s*[:：]?\s*([0-9]{1,3}(?:,[0-9]{3})+|[0-9]+)(?!\s*[0-9,]*\s*(?:개월|일|시|분))")
_TRANSFER_TO_RE = re.compile(r"([가-힣A-Za-z0-9*()]{2,20}?)\s*님?\s*(?:에게|께)\s")
_TRANSFER_NOISE_RE = re.compile(
    r"(?:자유\s*입출금|입출금|보통\s*예금|전자\s*금융|인터넷|모바일|스마트|폰뱅킹|오픈\s*뱅킹|타행|당행|FBS|CMS|ATM|현금\s*인출|"
    r"계좌\s*이체|이체\s*완료|송금\s*완료|이체|송금|출금|잔액|잔고|보냈어요|보냈습니다|님에게|에게)",
    re.IGNORECASE,
)


def parse_transfer_candidate(
    package_name: str,
    title: str,
    body: str,
    posted_at_ms: int | None,
    reason: str | None,
) -> dict | None:
    """소비 제외로 걸러진 알림 중 '내 계좌에서 돈이 나간 이체·송금'이면 확인 대기용 정보를 돌려준다."""
    if reason not in TRANSFER_HOLD_REASONS:
        return None
    pkg_info = _lookup_finance_package(str(package_name or "").strip())
    if not pkg_info:
        return None
    bank_name, _, channel_type = pkg_info
    title = str(title or "").strip()
    body = str(body or "").strip()
    full_text = f"{title}\n{body}".strip()
    if channel_type == "sms":
        # 문자는 '은행이 보낸 입출금 문자'일 때만 받는다(개인 번호·링크 문자는 제외).
        if not _is_bank_sms(title, full_text):
            return None
        m_bank = BANK_NAME_RE.search(full_text)
        bank_name = m_bank.group(0) if m_bank else "은행 문자"
    elif channel_type not in ("card_bank", "pay_app"):
        return None  # 메일·카톡은 사칭·광고가 섞여 있어 제외
    if not OUTGOING_TRANSFER_RE.search(full_text) or INCOMING_TRANSFER_RE.search(full_text):
        return None
    if NON_SPEND_TRANSFER_RE.search(full_text):
        return None

    amount = extract_amount_krw(full_text, is_cancel_context=False)
    if amount is None:
        m = _TRANSFER_BARE_AMOUNT_RE.search(full_text)
        amount = int(m.group(1).replace(",", "")) if m else None
    if not amount or amount <= 0:
        return None

    pay_date, pay_time, time_source = _extract_datetime_kst(full_text, sanitize_posted_at_ms(posted_at_ms))

    m_to = _TRANSFER_TO_RE.search(full_text + " ")
    if m_to:
        counterparty = m_to.group(1)
    else:
        counterparty = _clean_merchant_text(_TRANSFER_NOISE_RE.sub(" ", body or title))
        counterparty = re.sub(r"(?<![가-힣A-Za-z])\d[\d,]*(?![가-힣A-Za-z])", " ", counterparty)
    counterparty = re.sub(r"[()*]+", " ", counterparty)
    counterparty = re.sub(r"\s+", " ", counterparty).strip()
    if channel_type == "sms":
        # 문자에서는 '농협 장준혁'처럼 은행 이름이 앞에 붙으므로 떼어 낸다.
        counterparty = re.sub(r"\S*(?:은행|금고|뱅크|조합)\S*", " ", counterparty)  # 부산은행·MG새마을금고 등
        counterparty = re.sub(r"\s+", " ", BANK_NAME_RE.sub(" ", counterparty)).strip()
        counterparty = re.sub(r"(?i)\[?web\s*발신\]?", " ", counterparty)
        counterparty = re.sub(r"^[\s,.:;\-\[\]]+|[\s,.:;\-\[\]]+$", "", counterparty).strip()
    if len(counterparty) < 2 or counterparty in (bank_name, "토스"):
        counterparty = ""

    kind = "현금인출" if re.search(r"ATM|현금\s*인출", full_text, re.IGNORECASE) else "계좌이체"
    return {
        "amount": int(amount),
        "pay_date": pay_date,
        "pay_time": pay_time,
        "time_source": time_source,
        "counterparty": counterparty[:30],
        "bank": bank_name,
        "kind": kind,
        "source": f"notification:{package_name}",
        "raw_snippet": full_text[:200],
    }


# 이체 팝업이 '카드·페이 결제'에 뜨지 않도록 추가로 빼는 말
_PROMPT_PAYMENT_EXCLUDE = r"체크\s*카드|카드\s*출금|결제|승인|일시불|할부|구매|취소|환불"


def transfer_prompt_rules() -> dict:
    """안드로이드에서 '소비인가요?' 팝업을 띄울 알림 규칙. parse_transfer_candidate와 같은 정규식을 쓴다."""
    packages = sorted(
        pkg for pkg, (_, _, channel) in FINANCE_PACKAGES.items() if channel in ("card_bank", "pay_app")
    )
    return {
        "packages": packages,
        "outgoing": OUTGOING_TRANSFER_RE.pattern,
        "incoming": INCOMING_TRANSFER_RE.pattern,
        "exclude": f"(?:{NON_SPEND_TRANSFER_RE.pattern})|(?:{_PROMPT_PAYMENT_EXCLUDE})",
        # 문자 앱: 은행 이름이 있고 링크가 없는 문자만, 개인 번호(010) 발신은 제외 (_is_bank_sms와 같은 규칙)
        "sms_packages": sorted(pkg for pkg, (_, _, channel) in FINANCE_PACKAGES.items() if channel == "sms"),
        "sms_require": BANK_NAME_RE.pattern,
        "sms_sender": SMS_SENDER_OK_RE.pattern,  # 발신자 표시(제목)에 맞춰 본다
        "sms_web": WEB_SENDER_RE.pattern,
        "sms_block": SMS_LINK_RE.pattern,
    }
