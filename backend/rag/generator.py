"""
Grounded Response Generation Service.
Implements provider-independent generation with an authoritative, deterministic template fallback.
Enforces that eligibility statuses (PASS, FAIL, UNKNOWN) are strictly preserved from the rule engine.
Supports English, Kannada, Telugu, Tamil, and Malayalam.
"""
from typing import List, Dict, Any, Optional
import json
from urllib.request import Request, urlopen
from urllib.error import URLError, HTTPError
from backend.core.config import settings
from backend.schemas.eligibility import SchemeEligibilityResult, EligibilityStatus
from backend.schemas.user_profile import UserProfile
from backend.rag.context_builder import RAGContextBuilder
from backend.rag.translator import translate_batch
from backend.core.logging import logger

LANGUAGE_NAMES = {
    "en": "English",
    "kn": "Kannada",
    "te": "Telugu",
    "ta": "Tamil",
    "ml": "Malayalam",
}

LOCALIZED_TEXTS = {
    "en": {
        "intro_title": "### Personalized Government Scheme Assessment\n",
        "intro_desc": "Based on the details provided in your query, here is your transparent eligibility evaluation:\n",
        "no_match": "No specific schemes matched your exact profile yet. Please provide more details such as your occupation, annual family income, or state of residence.",
        "eligible_title": "#### Schemes You Appear Eligible For",
        "unknown_title": "#### Schemes Requiring Verification",
        "failed_title": "#### Schemes You Do Not Currently Qualify For",
        "near_miss_title": "#### Alternative Scheme Options (Near-Miss Recommendations)",
        "status_label": "Status",
        "status_unknown": "Needs Verification",
        "unmet_label": "Unmet Criterion",
        "benefits_label": "Benefits",
        "reason_label": "Reason",
        "docs_label": "Required Documents",
        "portal_label": "Official Portal",
        "official_link": "Official Link",
        "missing_label": "Missing Attributes",
        "why_alt_label": "Why this alternative:",
        "level_central": "Central",
        "level_state": "State",
        "reason_pass": "Applicant appears to satisfy all {count} mandatory criteria for {scheme}, subject to official document verification.",
        "reason_unknown": "Eligibility for {scheme} cannot be confirmed yet because {count} mandatory requirement(s) are unknown: {missing}.",
        "reason_fail": "Applicant does not meet {count} mandatory condition(s) for {scheme}.",
        "reason_no_rules": "Eligibility for {scheme} cannot be assessed because structured, verified criteria are not yet available. Check the official portal before relying on this entry.",
        "near_miss_pass": "Recommended alternative in {category}: Applicant appears to fully satisfy all criteria for {scheme}.",
        "near_miss_unknown": "Potential alternative in {category}: Does not fail mandatory conditions, but requires: {missing}.",
        "follow_up_header": "\n> **Targeted Follow-Up Question:**",
        "disclaimer": "\n*Note: Scheme recommendations are for informational discovery only. Official eligibility determinations and benefit approvals are made solely by the respective government authorities.*",
    },
    "kn": {
        "intro_title": "### ನಿಮ್ಮ ವಿವರಗಳಿಗೆ ಸಂಬಂಧಿಸಿದ ಸರ್ಕಾರಿ ಯೋಜನೆಗಳ ವಿಶ್ಲೇಷಣೆ\n",
        "intro_desc": "ನೀವು ಒದಗಿಸಿದ ಮಾಹಿತಿಯ ಆಧಾರದ ಮೇಲೆ ಕೆಳಗಿನ ಯೋಜನೆಗಳ ಅರ್ಹತೆಯನ್ನು ಪರಿಶೀಲಿಸಲಾಗಿದೆ:\n",
        "no_match": "ನಿಮ್ಮ ಪ್ರಶ್ನೆಗೆ ಹೊಂದಿಕೆಯಾಗುವ ಯಾವುದೇ ನೇರ ಯೋಜನೆಗಳು ಸದ್ಯಕ್ಕೆ ಪತ್ತೆಯಾಗಿಲ್ಲ. ದಯವಿಟ್ಟು ನಿಮ್ಮ ವಯಸ್ಸು, ವೃತ್ತಿ, ಅಥವಾ ಆದಾಯದ ಬಗ್ಗೆ ಹೆಚ್ಚಿನ ವಿವರಗಳನ್ನು ನೀಡಿ.",
        "eligible_title": "#### ನೀವು ಅರ್ಹತೆ ಹೊಂದಿರುವ ಯೋಜನೆಗಳು",
        "unknown_title": "#### ಪರಿಶೀಲನೆ ಅಗತ್ಯವಿರುವ ಯೋಜನೆಗಳು",
        "failed_title": "#### ಪ್ರಸ್ತುತ ಅರ್ಹತೆ ಹೊಂದಿರದ ಯೋಜನೆಗಳು",
        "near_miss_title": "#### ಪರ್ಯಾಯ ಯೋಜನೆಗಳ ಶಿಫಾರಸು",
        "status_label": "ಸ್ಥಿತಿ",
        "status_unknown": "ಪರಿಶೀಲನೆ ಅಗತ್ಯ",
        "unmet_label": "ಪೂರೈಸದ ಮಾನದಂಡ",
        "benefits_label": "ಪ್ರಯೋಜನಗಳು",
        "reason_label": "ಕಾರಣ",
        "docs_label": "ಅಗತ್ಯ ದಾಖಲೆಗಳು",
        "portal_label": "ಅಧಿಕೃತ ಪೋರ್ಟಲ್",
        "official_link": "ಅಧಿಕೃತ ಲಿಂಕ್",
        "missing_label": "ಅಪೂರ್ಣ ವಿವರಗಳು",
        "why_alt_label": "ಈ ಪರ್ಯಾಯ ಏಕೆ:",
        "level_central": "ಕೇಂದ್ರ",
        "level_state": "ರಾಜ್ಯ",
        "reason_pass": "{scheme} ಯೋಜನೆಯ ಎಲ್ಲಾ {count} ಕಡ್ಡಾಯ ಮಾನದಂಡಗಳನ್ನು ಅರ್ಜಿದಾರರು ಪೂರೈಸುತ್ತಾರೆ (ಅಧಿಕೃತ ದಾಖಲೆ ಪರಿಶೀಲನೆಗೆ ಒಳಪಟ್ಟಿರುತ್ತದೆ).",
        "reason_unknown": "{scheme} ಯೋಜನೆಗೆ {count} ಕಡ್ಡಾಯ ವಿವರಗಳು ({missing}) ತಿಳಿದಿಲ್ಲದ ಕಾರಣ ಅರ್ಹತೆಯನ್ನು ಇನ್ನೂ ಖಚಿತಪಡಿಸಲು ಸಾಧ್ಯವಾಗಿಲ್ಲ.",
        "reason_fail": "{scheme} ಯೋಜನೆಯ {count} ಕಡ್ಡಾಯ ಷರತ್ತುಗಳನ್ನು ಅರ್ಜಿದಾರರು ಪೂರೈಸುತ್ತಿಲ್ಲ.",
        "reason_no_rules": "{scheme} ಯೋಜನೆಗೆ ರಚನಾತ್ಮಕ ಅರ್ಹತಾ ನಿಯಮಗಳು ಇನ್ನೂ ಲಭ್ಯವಿಲ್ಲದ ಕಾರಣ ಪರಿಶೀಲಿಸಲು ಸಾಧ್ಯವಿಲ್ಲ. ದಯವಿಟ್ಟು ಅಧಿಕೃತ ಪೋರ್ಟಲ್ ಪರಿಶೀಲಿಸಿ.",
        "near_miss_pass": "{category} ವಿಭಾಗದಲ್ಲಿ ಶಿಫಾರಸು ಮಾಡಲಾದ ಪರ್ಯಾಯ: {scheme} ಯೋಜನೆಯ ಎಲ್ಲಾ ಮಾನದಂಡಗಳನ್ನು ಅರ್ಜಿದಾರರು ಪೂರೈಸುತ್ತಾರೆ.",
        "near_miss_unknown": "{category} ವಿಭಾಗದಲ್ಲಿ ಸಂಭಾವ್ಯ ಪರ್ಯಾಯ: ಕಡ್ಡಾಯ ಷರತ್ತುಗಳು ವಿಫಲವಾಗಿಲ್ಲ, ಆದರೆ ಈ ವಿವರಗಳು ಅಗತ್ಯವಿದೆ: {missing}.",
        "follow_up_header": "\n> **ಮುಂದುವರಿದ ಪ್ರಶ್ನೆ:**",
        "disclaimer": "\n*ಗಮನಿಸಿ: ಈ ಶಿಫಾರಸುಗಳು ಮಾಹಿತಿ ಉದ್ದೇಶಗಳಿಗಾಗಿ ಮಾತ್ರ. ಅಂತಿಮ ಅರ್ಹತೆ ಮತ್ತು ಅರ್ಜಿ ಅನುಮೋದನೆಯನ್ನು ಸಂಬಂಧಪಟ್ಟ ಸರ್ಕಾರಿ ಪ್ರಾಧಿಕಾರವೇ ನಿರ್ಧರಿಸುತ್ತದೆ.*",
    },
    "te": {
        "intro_title": "### మీ వివరాల ఆధారంగా ప్రభుత్వ పథకాల మూల్యాంకనం\n",
        "intro_desc": "మీరు అందించిన సమాచారం ఆధారంగా క్రింది పథకాల అర్హతను పరిశీలించడమైనది:\n",
        "no_match": "మీ ప్రొఫైల్‌కు సరిపోలే నిర్దిష్ట పథకాలు ఏవీ ఇంకా కనుగొనబడలేదు. దయచేసి మీ వయస్సు, వృత్తి లేదా వార్షిక ఆదాయం వంటి మరిన్ని వివరాలను అందించండి.",
        "eligible_title": "#### మీరు అర్హత కలిగిన పథకాలు",
        "unknown_title": "#### పరిశీలన అవసరమైన పథకాలు",
        "failed_title": "#### ప్రస్తుతం మీకు అర్హత లేని పథకాలు",
        "near_miss_title": "#### ప్రత్యామ్నాయ పథకాల సిఫార్సు",
        "status_label": "స్థితి",
        "status_unknown": "పరిశీలన అవసరం",
        "unmet_label": "పూర్తి కాని నిబంధన",
        "benefits_label": "ప్రయోజనాలు",
        "reason_label": "కారణం",
        "docs_label": "కావలసిన పత్రాలు",
        "portal_label": "అధికారిక పోర్టల్",
        "official_link": "అధికారిక లింక్",
        "missing_label": "అసంపూర్ణ వివరాలు",
        "why_alt_label": "ఈ ప్రత్యామ్నాయం ఎందుకు:",
        "level_central": "కేంద్ర",
        "level_state": "రాష్ట్ర",
        "reason_pass": "అధికారిక పత్రాల పరిశీలనకు లోబడి, {scheme} పథకం యొక్క అన్ని {count} తప్పనిసరి అర్హతలను దరఖాస్తుదారుడు పూర్తి చేస్తున్నట్లు కనిపిస్తోంది.",
        "reason_unknown": "{count} తప్పనిసరి వివరాలు ({missing}) ఇంకా తెలియకపోవడంతో {scheme} పథకానికి అర్హతను ఇంకా నిర్ధారించలేము.",
        "reason_fail": "{scheme} పథకం యొక్క {count} తప్పనిసరి నిబంధనలను దరఖాస్తుదారుడు పూర్తి చేయడం లేదు.",
        "reason_no_rules": "{scheme} పథకానికి నిర్ధారిత అర్హత నియమాలు ఇంకా అందుబాటులో లేనందున అర్హతను అంచనా వేయలేము. దయచేసి అధికారిక పోర్టల్‌ను తనిఖీ చేయండి.",
        "near_miss_pass": "{category} విభాగంలో సిఫార్సు చేయబడిన ప్రత్యామ్నాయం: {scheme} పథకం యొక్క అన్ని అర్హతలను దరఖాస్తుదారుడు పూర్తి చేస్తున్నారు.",
        "near_miss_unknown": "{category} విభాగంలో సంభావ్య ప్రత్యామ్నాయం: తప్పనిసరి నిబంధనలు విఫలం కాలేదు, కానీ ఈ వివరాలు అవసరం: {missing}.",
        "follow_up_header": "\n> **తదుపరి ప్రశ్న:**",
        "disclaimer": "\n*గమనిక: పథకాల సిఫార్సులు కేవలం సమాచార అవగాహన కోసం మాత్రమే. తుది అర్హత మరియు దరఖాస్తు ఆమోదం సంబంధిత ప్రభుత్వ విభాగం ద్వారానే నిర్ణయించబడుతుంది.*",
    },
    "ta": {
        "intro_title": "### உங்கள் விவரங்களின் அடிப்படையிலான அரசு நலத்திட்ட மதிப்பீடு\n",
        "intro_desc": "நீங்கள் வழங்கிய தகவல்களின் அடிப்படையில் கீழ்வரும் திட்டங்களுக்கான தகுதி மதிப்பீடு செய்யப்பட்டுள்ளது:\n",
        "no_match": "உங்கள் விவரங்களுடன் பொருந்தும் திட்டங்கள் எதுவும் தற்போது கண்டறியப்படவில்லை. தயவுசெய்து உங்கள் வயது, தொழில் அல்லது குடும்ப வருமானம் பற்றிய கூடுதல் விவரங்களை வழங்கவும்.",
        "eligible_title": "#### நீங்கள் தகுதி பெற்றுள்ள திட்டங்கள்",
        "unknown_title": "#### சரிபார்ப்பு தேவைப்படும் திட்டங்கள்",
        "failed_title": "#### நீங்கள் தற்போது தகுதி பெறாத திட்டங்கள்",
        "near_miss_title": "#### மாற்றுத் திட்டப் பரிந்துரைகள்",
        "status_label": "நிலை",
        "status_unknown": "சரிபார்ப்பு தேவை",
        "unmet_label": "பூர்த்தி செய்யப்படாத நிபந்தனை",
        "benefits_label": "நன்மைகள்",
        "reason_label": "காரணம்",
        "docs_label": "தேவையான ஆவணங்கள்",
        "portal_label": "அதிகாரப்பூர்வ தளம்",
        "official_link": "அதிகாரப்பூர்வ இணைப்பு",
        "missing_label": "விடுபட்ட விவரங்கள்",
        "why_alt_label": "இந்த மாற்று ஏன்:",
        "level_central": "மத்திய",
        "level_state": "மாநில",
        "reason_pass": "அதிகாரப்பூர்வ ஆவணச் சரிபார்ப்புக்கு உட்பட்டு, {scheme} திட்டத்தின் அனைத்து {count} கட்டாய தகுதிகளையும் விண்ணப்பதாரர் பூர்த்தி செய்கிறார்.",
        "reason_unknown": "{count} கட்டாய விவரங்கள் ({missing}) இன்னும் தெரியாததால் {scheme} திட்டத்திற்கான தகுதியை உறுதிப்படுத்த முடியவில்லை.",
        "reason_fail": "{scheme} திட்டத்தின் {count} கட்டாய நிபந்தனைகளை விண்ணப்பதாரர் பூர்த்தி செய்யவில்லை.",
        "reason_no_rules": "{scheme} திட்டத்திற்கு கட்டமைக்கப்பட்ட தகுதி விதிகள் இன்னும் இல்லாததால் தகுதியை மதிப்பிட முடியவில்லை. அதிகாரப்பூர்வ தளத்தைப் பார்க்கவும்.",
        "near_miss_pass": "{category} பிரிவில் பரிந்துரைக்கப்பட்ட மாற்றுத் திட்டம்: {scheme} திட்டத்தின் அனைத்து தகுதிகளையும் விண்ணப்பதாரர் பூர்த்தி செய்கிறார்.",
        "near_miss_unknown": "{category} பிரிவில் சாத்தியமான மாற்றுத் திட்டம்: கட்டாய நிபந்தனைகள் தோல்வியடையவில்லை, ஆனால் இவை தேவை: {missing}.",
        "follow_up_header": "\n> **தொடர் கேள்வி:**",
        "disclaimer": "\n*குறிப்பு: இந்தத் திட்டப் பரிந்துரைகள் தகவல் அறிவதற்காக மட்டுமே. அதிகாரப்பூர்வ தகுதி மற்றும் விண்ணப்ப ஒப்புதல் சம்பந்தப்பட்ட அரசுத் துறையினரால் மட்டுமே தீர்மானிக்கப்படும்.*",
    },
    "ml": {
        "intro_title": "### നിങ്ങളുടെ വിവരങ്ങളെ അടിസ്ഥാനമാക്കിയുള്ള സർക്കാർ പദ്ധതി വിലയിരുത്തൽ\n",
        "intro_desc": "നിങ്ങൾ നൽകിയ വിവരങ്ങളുടെ അടിസ്ഥാനത്തിൽ താഴെ പറയുന്ന പദ്ധതികളുടെ അർഹത പരിശോധിച്ചിരിക്കുന്നു:\n",
        "no_match": "നിങ്ങളുടെ പ്രൊഫൈലുമായി പൊരുത്തപ്പെടുന്ന നിർദ്ദിഷ്ട പദ്ധതികളൊന്നും ഇതുവരെ കണ്ടെത്തിയില്ല. ദയവായി നിങ്ങളുടെ പ്രായം, തൊഴിൽ അല്ലെങ്കിൽ വാർഷിക വരുമാനം എന്നിവ വ്യക്തമാക്കുക.",
        "eligible_title": "#### നിങ്ങൾക്ക് അർഹതയുള്ള പദ്ധതികൾ",
        "unknown_title": "#### പരിശോധന ആവശ്യമുള്ള പദ്ധതികൾ",
        "failed_title": "#### നിലവിൽ നിങ്ങൾക്ക് അർഹതയില്ലാത്ത പദ്ധതികൾ",
        "near_miss_title": "#### ഇതര പദ്ധതി നിർദ്ദേശങ്ങൾ",
        "status_label": "നില",
        "status_unknown": "പരിശോധന ആവശ്യമാണ്",
        "unmet_label": "പാലിക്കാത്ത നിബന്ധന",
        "benefits_label": "ആനുകൂല്യങ്ങൾ",
        "reason_label": "കാരണം",
        "docs_label": "ആവശ്യമായ രേഖകൾ",
        "portal_label": "ഔദ്യോഗിക പോർട്ടൽ",
        "official_link": "ഔദ്യോഗിക ലിങ്ക്",
        "missing_label": "ലഭ്യമല്ലാത്ത വിവരങ്ങൾ",
        "why_alt_label": "എന്തുകൊണ്ട് ഈ ഇതരമാർഗ്ഗം:",
        "level_central": "കേന്ദ്ര",
        "level_state": "സംസ്ഥാന",
        "reason_pass": "ഔദ്യോഗിക രേഖാ പരിശോധനയ്ക്ക് വിധേയമായി, {scheme} പദ്ധതിയുടെ എല്ലാ {count} നിർബന്ധിത യോഗ്യതകളും അപേക്ഷകൻ പാലിക്കുന്നുണ്ട്.",
        "reason_unknown": "{count} നിർബന്ധിത വിവരങ്ങൾ ({missing}) ലഭ്യമല്ലാത്തതിനാൽ {scheme} പദ്ധതിക്കുള്ള അർഹത ഇതുവരെ സ്ഥിരീകരിക്കാനായിട്ടില്ല.",
        "reason_fail": "{scheme} പദ്ധതിയുടെ {count} നിർബന്ധിത നിബന്ധനകൾ അപേക്ഷകൻ പാലിക്കുന്നില്ല.",
        "reason_no_rules": "{scheme} പദ്ധതിക്ക് വ്യക്തമായ യോഗ്യതാ മാനദണ്ഡങ്ങൾ ലഭ്യമല്ലാത്തതിനാൽ അർഹത വിലയിരുത്താനാവില്ല. ദയവായി ഔദ്യോഗിക പോർട്ടൽ പരിശോധിക്കുക.",
        "near_miss_pass": "{category} വിഭാഗത്തിലെ അനുയോജ്യമായ ഇതര പദ്ധതി: {scheme} പദ്ധതിയുടെ എല്ലാ മാനദണ്ഡങ്ങളും അപേക്ഷകൻ പാലിക്കുന്നുണ്ട്.",
        "near_miss_unknown": "{category} വിഭാഗത്തിലെ സാധ്യമായ ഇതര പദ്ധതി: നിർബന്ധിത നിബന്ധനകൾ പരാജയപ്പെട്ടിട്ടില്ല, പക്ഷേ ഈ വിവരങ്ങൾ ആവശ്യമാണ്: {missing}.",
        "follow_up_header": "\n> **തുടർ ചോദ്യം:**",
        "disclaimer": "\n*ശ്രദ്ധിക്കുക: ഈ പദ്ധതി നിർദ്ദേശങ്ങൾ വിവര ആവശ്യങ്ങൾക്ക് മാത്രമുള്ളതാണ്. ഔദ്യോഗിക അർഹതയും അപേക്ഷാ അംഗീകാരവും ബന്ധപ്പെട്ട സർക്കാർ അധികാരികൾ മാത്രമാണ് തീരുമാനിക്കുന്നത്.*",
    },
}


class ResponseGenerator:
    def __init__(self, provider: str = None):
        self.provider = provider or settings.LLM_PROVIDER
        self.last_used_llm = False

    def generate_response(
        self,
        query: str,
        profile: UserProfile,
        recommended_schemes: List[SchemeEligibilityResult],
        schemes_data_map: Dict[str, Any],
        language: str = "en",
        follow_up_question: Optional[str] = None,
        near_misses: Optional[List[SchemeEligibilityResult]] = None,
    ) -> str:
        """
        Synthesizes grounded conversational response in English, Kannada, Telugu, Tamil, or Malayalam.
        Uses deterministic generation by default or if external LLM provider fails/is unconfigured.
        """
        self.last_used_llm = False
        lang_code = language if language in LOCALIZED_TEXTS else "en"

        if self.provider == "ollama":
            try:
                answer = self._generate_ollama(
                    query, profile, recommended_schemes, schemes_data_map, lang_code, follow_up_question, near_misses
                )
                self.last_used_llm = True
                return answer
            except Exception as e:
                logger.warning(f"Ollama generation failed ({e}), falling back to deterministic response.")

        elif self.provider == "gemini" and settings.LLM_API_KEY:
            try:
                answer = self._generate_gemini(
                    query, profile, recommended_schemes, schemes_data_map, lang_code, follow_up_question, near_misses
                )
                self.last_used_llm = True
                return answer
            except Exception as e:
                logger.warning(f"Gemini generation failed ({e}), falling back to deterministic response.")

        # Authoritative deterministic generation
        return self._generate_deterministic(
            query, profile, recommended_schemes, schemes_data_map, lang_code, follow_up_question, near_misses
        )

    @staticmethod
    def _format_missing_attributes(attrs: List[str], lang_code: str = "en") -> str:
        """Formats raw profile attribute identifiers into localized readable labels."""
        labels_by_lang = {
            "en": {
                "age": "Age",
                "annual_income": "Annual Income",
                "state": "State",
                "residence_type": "Residence Type",
                "occupation": "Occupation",
                "education_level": "Education Level",
                "is_student": "Student Status",
                "gender": "Gender",
                "social_category": "Social Category",
                "is_disabled": "Disability Status",
                "disability_percentage": "Disability Percentage",
                "land_ownership_ha": "Agricultural Land (Hectares)",
                "has_bpl_card": "BPL / Antyodaya Card",
                "unemployed_duration_months": "Unemployment Duration",
            },
            "kn": {
                "age": "ವಯಸ್ಸು",
                "annual_income": "ವಾರ್ಷಿಕ ಆದಾಯ",
                "state": "ರಾಜ್ಯ",
                "residence_type": "ವಾಸಸ್ಥಳದ ಪ್ರಕಾರ",
                "occupation": "ಉದ್ಯೋಗ",
                "education_level": "ಶೈಕ್ಷಣಿಕ ಅರ್ಹತೆ",
                "is_student": "ವಿದ್ಯಾರ್ಥಿ ಸ್ಥಿತಿ",
                "gender": "ಲಿಂಗ",
                "social_category": "ಸಾಮಾಜಿಕ ವರ್ಗ",
                "is_disabled": "ಅಂಗವಿಕಲತೆ ಸ್ಥಿತಿ",
                "disability_percentage": "ಅಂಗವಿಕಲತೆ ಶೇಕಡಾವಾರು",
                "land_ownership_ha": "ಕೃಷಿ ಭೂಮಿ (ಹೆಕ್ಟೇರ್)",
                "has_bpl_card": "ಬಿಪಿಎಲ್ / ಅಂತ್ಯೋದಯ ಕಾರ್ಡ್",
                "unemployed_duration_months": "ನಿರುದ್ಯೋಗ ಅವಧಿ",
            },
            "te": {
                "age": "వయస్సు",
                "annual_income": "వార్షిక ఆదాయం",
                "state": "రాష్ట్రం",
                "residence_type": "నివాస రకం",
                "occupation": "వృత్తి",
                "education_level": "విద్యా అర్హత",
                "is_student": "విద్యార్థి స్థితి",
                "gender": "లింగం",
                "social_category": "సామాజిక వర్గం",
                "is_disabled": "దివ్యాంగుల స్థితి",
                "disability_percentage": "దివ్యాంగుల శాతం",
                "land_ownership_ha": "వ్యవసాయ భూమి (హెక్టార్లు)",
                "has_bpl_card": "బిపిఎల్ / అంత్యోదయ కార్డు",
                "unemployed_duration_months": "నిరుద్యోగ కాలం",
            },
            "ta": {
                "age": "வயது",
                "annual_income": "ஆண்டு வருமானம்",
                "state": "மாநிலம்",
                "residence_type": "வசிப்பிட வகை",
                "occupation": "தொழில்",
                "education_level": "கல்வித் தகுதி",
                "is_student": "மாணவர் நிலை",
                "gender": "பாலினம்",
                "social_category": "சமூகப் பிரிவு",
                "is_disabled": "மாற்றுத்திறனாளி நிலை",
                "disability_percentage": "மாற்றுத்திறன் சதவீதம்",
                "land_ownership_ha": "விவசாய நிலம் (ஹெக்டேர்)",
                "has_bpl_card": "BPL / அந்தியோதயா அட்டை",
                "unemployed_duration_months": "வேலையின்மை காலம்",
            },
            "ml": {
                "age": "പ്രായം",
                "annual_income": "വാർഷിക വരുമാനം",
                "state": "സംസ്ഥാനം",
                "residence_type": "താമസസ്ഥലത്തിന്റെ തരം",
                "occupation": "തൊഴിൽ",
                "education_level": "വിദ്യാഭ്യാസ യോഗ്യത",
                "is_student": "വിദ്യാർത്ഥി നില",
                "gender": "ലിംഗം",
                "social_category": "സാമൂഹിക വിഭാഗം",
                "is_disabled": "ഭിന്നശേഷി നില",
                "disability_percentage": "ഭിന്നശേഷി ശതമാനം",
                "land_ownership_ha": "കൃഷിഭൂമി (ഹെക്ടർ)",
                "has_bpl_card": "ബിപിഎൽ / അന്ത്യോദയ കാർഡ്",
                "unemployed_duration_months": "തൊഴിലില്ലായ്മ കാലയളവ്",
            },
        }
        labels = labels_by_lang.get(lang_code, labels_by_lang["en"])
        return ", ".join(labels.get(a, a.replace("_", " ").title()) for a in attrs)

    @staticmethod
    def _localized_reason(res: SchemeEligibilityResult, scheme_name: str, loc: Dict[str, str], lang_code: str) -> str:
        """Returns a localized eligibility explanation while preserving exact rule counts."""
        if lang_code == "en" and res.summary_explanation:
            return res.summary_explanation
        if res.missing_attributes == ["scheme_specific_criteria"] and not res.criteria_results:
            return loc["reason_no_rules"].format(scheme=scheme_name)
        if res.overall_status == EligibilityStatus.PASS:
            return loc["reason_pass"].format(count=res.mandatory_passed_count, scheme=scheme_name)
        if res.overall_status == EligibilityStatus.FAIL:
            return loc["reason_fail"].format(count=res.mandatory_failed_count, scheme=scheme_name)
        visible_missing = [a for a in res.missing_attributes if a != "scheme_specific_criteria"]
        missing_str = ResponseGenerator._format_missing_attributes(visible_missing, lang_code) or "-"
        return loc["reason_unknown"].format(
            count=res.mandatory_unknown_count,
            scheme=scheme_name,
            missing=missing_str,
        )

    def _generate_deterministic(
        self,
        query: str,
        profile: UserProfile,
        recommended_schemes: List[SchemeEligibilityResult],
        schemes_data_map: Dict[str, Any],
        language: str = "en",
        follow_up_question: Optional[str] = None,
        near_misses: Optional[List[SchemeEligibilityResult]] = None,
    ) -> str:
        """Assembles structured, verifiable markdown response from verified records in the requested language."""
        lang_code = language if language in LOCALIZED_TEXTS else "en"
        loc = LOCALIZED_TEXTS[lang_code]
        lines = []

        # Intro
        lines.append(loc["intro_title"])
        lines.append(loc["intro_desc"])

        if not recommended_schemes:
            lines.append(loc["no_match"])
            return "\n".join(lines)

        # 1. Eligible schemes (PASS)
        eligible = [r for r in recommended_schemes if r.overall_status == EligibilityStatus.PASS]
        # 2. Needs more info (UNKNOWN)
        unknown = [r for r in recommended_schemes if r.overall_status == EligibilityStatus.UNKNOWN]
        # 3. Ineligible (FAIL)
        failed = [r for r in recommended_schemes if r.overall_status == EligibilityStatus.FAIL]

        # Batch-translate dynamic English scheme content when a non-English language is active
        trans_map: Dict[str, str] = {}
        if lang_code != "en":
            to_translate: List[str] = []
            for res in eligible + unknown:
                s_data = schemes_data_map.get(res.scheme_id, {})
                ben = res.benefits_summary or s_data.get("benefits_summary") or ""
                if ben:
                    to_translate.append(ben)
                if res in eligible and s_data.get("required_documents"):
                    to_translate.append(", ".join(s_data["required_documents"][:4]))
                if s_data.get("source_title"):
                    to_translate.append(s_data["source_title"])
            if failed and not eligible:
                for res in failed:
                    for fc in res.failed_criteria:
                        if fc.name:
                            to_translate.append(fc.name)
                        if fc.reason:
                            to_translate.append(fc.reason)
            if near_misses:
                for alt in near_misses:
                    s_data = schemes_data_map.get(alt.scheme_id, {})
                    ben = alt.benefits_summary or s_data.get("benefits_summary") or ""
                    if ben:
                        to_translate.append(ben)
                    if s_data.get("category"):
                        to_translate.append(s_data["category"])
                    if s_data.get("source_title"):
                        to_translate.append(s_data["source_title"])

            unique_texts = list(dict.fromkeys(to_translate))
            if unique_texts:
                translated_list = translate_batch(unique_texts, lang_code)
                trans_map = dict(zip(unique_texts, translated_list))

        def tr(text: Optional[str]) -> str:
            if not text:
                return ""
            return trans_map.get(text, text)

        # Render Confirmed Matches
        if eligible:
            lines.append(loc["eligible_title"])
            lines.append("")
            for idx, res in enumerate(eligible, start=1):
                s_data = schemes_data_map.get(res.scheme_id, {})
                scheme_name = s_data.get("name_kannada") if lang_code == "kn" and s_data.get("name_kannada") else res.scheme_name
                raw_level = (s_data.get("level") or "central").lower()
                level_str = loc["level_state"] if raw_level == "state" else loc["level_central"]
                lines.append(f"**{idx}. {scheme_name}** ({level_str})")
                benefits_txt = tr(res.benefits_summary or s_data.get("benefits_summary"))
                lines.append(f"- **{loc['benefits_label']}:** {benefits_txt}")
                lines.append(f"- **{loc['reason_label']}:** {self._localized_reason(res, scheme_name, loc, lang_code)}")
                if s_data.get("required_documents"):
                    docs_str = tr(", ".join(s_data["required_documents"][:4]))
                    lines.append(f"- **{loc['docs_label']}:** {docs_str}")
                if s_data.get("official_portal_url"):
                    portal_title = tr(s_data.get("source_title")) or loc["official_link"]
                    lines.append(f"- **{loc['portal_label']}:** [{portal_title}]({s_data['official_portal_url']})")
                lines.append("")

        # Render Potential Matches requiring more info
        if unknown:
            lines.append(loc["unknown_title"])
            lines.append("")
            for idx, res in enumerate(unknown, start=1):
                s_data = schemes_data_map.get(res.scheme_id, {})
                scheme_name = s_data.get("name_kannada") if lang_code == "kn" and s_data.get("name_kannada") else res.scheme_name
                lines.append(f"**{idx}. {scheme_name}**")
                lines.append(f"- **{loc['status_label']}:** {loc['status_unknown']} — {self._localized_reason(res, scheme_name, loc, lang_code)}")
                visible_missing = [a for a in res.missing_attributes if a != "scheme_specific_criteria"]
                if visible_missing:
                    lines.append(f"- **{loc['missing_label']}:** {self._format_missing_attributes(visible_missing, lang_code)}")
                benefits_txt = tr(res.benefits_summary or s_data.get("benefits_summary"))
                lines.append(f"- **{loc['benefits_label']}:** {benefits_txt}")
                if s_data.get("official_portal_url"):
                    portal_title = tr(s_data.get("source_title")) or loc["official_link"]
                    lines.append(f"- **{loc['portal_label']}:** [{portal_title}]({s_data['official_portal_url']})")
                lines.append("")

        # Render Ineligible schemes (with reasons)
        if failed and not eligible:
            lines.append(loc["failed_title"])
            lines.append("")
            for idx, res in enumerate(failed, start=1):
                s_data = schemes_data_map.get(res.scheme_id, {})
                scheme_name = s_data.get("name_kannada") if lang_code == "kn" and s_data.get("name_kannada") else res.scheme_name
                lines.append(f"**{idx}. {scheme_name}**")
                for fc in res.failed_criteria:
                    lines.append(f"- **{loc['unmet_label']} ({tr(fc.name)}):** {tr(fc.reason)} *(Source: {fc.source_citation})*")
                lines.append("")

        # Render Near-Miss Alternatives if user failed
        if near_misses:
            lines.append(loc["near_miss_title"])
            lines.append("")
            for idx, alt in enumerate(near_misses, start=1):
                s_data = schemes_data_map.get(alt.scheme_id, {})
                scheme_name = s_data.get("name_kannada") if lang_code == "kn" and s_data.get("name_kannada") else alt.scheme_name
                cat_label = tr(s_data.get("category") or "Welfare")
                if lang_code == "en" and alt.near_miss_reason:
                    why_txt = alt.near_miss_reason
                elif alt.overall_status == EligibilityStatus.PASS:
                    why_txt = loc["near_miss_pass"].format(category=cat_label, scheme=scheme_name)
                else:
                    missing_str = self._format_missing_attributes(alt.missing_attributes, lang_code) or "-"
                    why_txt = loc["near_miss_unknown"].format(category=cat_label, missing=missing_str)
                lines.append(f"**{idx}. {scheme_name}**")
                lines.append(f"- **{loc['why_alt_label']}** {why_txt}")
                benefits_txt = tr(alt.benefits_summary or s_data.get("benefits_summary"))
                lines.append(f"- **{loc['benefits_label']}:** {benefits_txt}")
                if s_data.get("official_portal_url"):
                    portal_title = tr(s_data.get("source_title")) or loc["official_link"]
                    lines.append(f"- **{loc['portal_label']}:** [{portal_title}]({s_data['official_portal_url']})")
                lines.append("")

        # Adaptive Follow-up question callout
        if follow_up_question:
            lines.append(f"{loc['follow_up_header']}\n> {follow_up_question}\n")

        # Official Disclaimer
        lines.append("---")
        lines.append(loc["disclaimer"])

        return "\n".join(lines)

    def _generate_ollama(
        self, query, profile, recommended_schemes, schemes_data_map, language, follow_up_question, near_misses
    ) -> str:
        """Generate conversational response via local Ollama instance with strict evidence grounding."""
        context = RAGContextBuilder.build_context(
            recommended_schemes, profile, schemes_data_map, language
        )
        lang_name = LANGUAGE_NAMES.get(language, "English")
        prompt = f"""You are Sahayaka, an official multilingual Indian government scheme discovery assistant.
Reply in {lang_name}. Be warm, concise, and easy to understand.

USER MESSAGE:
{query}

VERIFIED BACKEND EVIDENCE (scheme details, citations and eligibility statuses):
{context}

FOLLOW-UP QUESTION TO INCLUDE:
{follow_up_question or 'None'}

INSTRUCTIONS:
1. Base your answer strictly on the provided evidence.
2. Preserve every PASS, FAIL, and UNKNOWN status exactly as provided; never make a different eligibility decision.
3. Do not invent any benefits or conditions.
4. End with an informational disclaimer.
"""
        payload = {
            "model": settings.LLM_MODEL_NAME or "llama3.2:3b",
            "messages": [
                {"role": "system", "content": "You generate grounded explanations. Never override structured eligibility evidence."},
                {"role": "user", "content": prompt},
            ],
            "stream": False,
            "options": {"temperature": 0.2},
        }
        url = f"{settings.OLLAMA_BASE_URL.rstrip('/')}/api/chat"
        req = Request(
            url,
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json"},
        )
        timeout = getattr(settings, "OLLAMA_TIMEOUT_SECONDS", 90)
        with urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            msg = data.get("message", {}) or {}
            content = msg.get("content", "")
            if not content:
                content = data.get("response", "")
            return content.strip()

    def _generate_gemini(
        self, query, profile, recommended_schemes, schemes_data_map, language, follow_up_question, near_misses
    ) -> str:
        """Invokes Gemini API with strict grounding instructions."""
        context = RAGContextBuilder.build_context(recommended_schemes, profile, schemes_data_map, language)
        lang_name = LANGUAGE_NAMES.get(language, "English")
        prompt = f"""
You are an official Multilingual Government Scheme Assistant for India, Karnataka, Andhra Pradesh, Tamil Nadu, and Kerala.
Language: {lang_name}

User Query: {query}

EVIDENCE & ELIGIBILITY VERIFICATION:
{context}

Follow-up Question to include if applicable: {follow_up_question or 'None'}

INSTRUCTIONS:
1. Base your answer strictly on the provided evidence.
2. Preserve all PASS, FAIL, UNKNOWN eligibility statuses determined by the rule engine. Never contradict them.
3. Include official portal URLs and citations.
4. Do not invent any benefits, income limits, or deadlines.
5. End with the official disclaimer.
"""
        try:
            from google import genai
            client = genai.Client(api_key=settings.LLM_API_KEY)
            response = client.models.generate_content(
                model=settings.LLM_MODEL_NAME or "gemini-2.5-flash",
                contents=prompt,
            )
            return response.text
        except ImportError:
            import google.generativeai as legacy_genai
            legacy_genai.configure(api_key=settings.LLM_API_KEY)
            model = legacy_genai.GenerativeModel(settings.LLM_MODEL_NAME)
            response = model.generate_content(prompt)
            return response.text
