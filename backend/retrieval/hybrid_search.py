"""
Hybrid Retrieval and Eligibility-Aware Ranking Service.
Fuses semantic vector similarity (FAISS) with lexical BM25 matching,
evaluates eligibility across the verified catalog, preserves strict demographic
and state boundaries, and ranks results by query + profile relevance.
"""
import re
from typing import List, Dict, Any, Tuple, Set
from collections import defaultdict
from backend.retrieval.vector_store import VectorStore
from backend.retrieval.bm25_search import BM25Retriever
from backend.eligibility.engine import EligibilityEngine
from backend.schemas.user_profile import UserProfile
from backend.schemas.eligibility import (
    SchemeEligibilityResult,
    EligibilityStatus,
    CriterionResult,
    EligibilityOperator,
)


DOMAIN_KEYWORDS: Dict[str, Tuple[str, ...]] = {
    "pension": (
        "pension", "old age", "senior citizen", "elderly", "retired", "widow",
        "ಪಿಂಚಣಿ", "ಹಿರಿಯ ನಾಗರಿಕ", "ವೃದ್ಧ", "ವಿಧವಾ",
        "పెన్షన్", "పింఛన్", "వృద్ధ",
        "ஓய்வூதியம்", "பென்ஷன்",
        "പെൻഷൻ", "മുതിർന്ന പൗരൻ",
    ),
    "farmer": (
        "farmer", "farming", "agriculture", "agricultural", "crop", "kisan", "raitha",
        "rythu", "krishi", "land", "acre", "hectare", "dairy", "fisherman", "fishery",
        "ರೈತ", "ಕೃಷಿ", "రైతు", "వ్యవసాయం", "விவசாயி", "കർഷകൻ", "കൃഷി",
    ),
    "student": (
        "student", "scholarship", "college", "school", "university", "education",
        "study", "studying", "tuition", "hostel", "vidyasiri", "merit",
        "ವಿದ್ಯಾರ್ಥಿ", "ವಿದ್ಯಾರ್ಥಿವೇತನ", "విద్యార్థి", "மாணவர்", "വിദ്യാർത്ഥി",
    ),
    "unemployed": (
        "unemployed", "jobless", "youth allowance", "yuva nidhi", "skill",
        "training", "employment", "graduate", "diploma", "job",
        "ನಿರುದ್ಯೋಗಿ", "ಕೆಲಸವಿಲ್ಲ", "నిరుద్యోగి", "வேலையில்லாத", "തൊഴിൽരഹിതൻ",
    ),
    "women": (
        "woman", "women", "female", "girl", "widow", "maternity", "pregnant",
        "lactating", "gruha lakshmi", "shakti", "ladli", "bhagyalakshmi",
        "ಮಹಿಳೆ", "ಮಹಿಳಾ", "ಹೆಣ್ಣು", "మహిళ", "பெண்", "மகளிர்", "സ്ത്രീ", "വനിത",
    ),
    "disability": (
        "disabled", "disability", "divyang", "handicapped", "udid",
        "ಅಂಗವಿಕಲ", "ವಿಕಲಚೇತನ", "ವಿಶೇಷ ಚೇತನ",
    ),
    "health": (
        "health", "medical", "hospital", "treatment", "surgery", "insurance",
        "ayushman", "aarogyasri", "maternity", "delivery",
        "ಆರೋಗ್ಯ", "ಚಿಕಿತ್ಸೆ", "ఆరోగ్య", "மருத்துவ", "ആരോഗ്യം",
    ),
    "housing": (
        "house", "housing", "home", "awas", "shelter", "ಮನೆ", "ವಸತಿ",
    ),
    "food": (
        "ration", "bpl", "food", "grain", "rice", "anna bhagya", "electricity",
        "lpg", "gas", "ಪಡಿತರ", "ಅನ್ನ ಭಾಗ್ಯ",
    ),
    "business": (
        "loan", "business", "enterprise", "mudra", "startup", "stand up",
        "self employed", "artisan", "vendor", "hawker", "shop", "msme", "credit",
        "ಸಾಲ", "ವ್ಯಾಪಾರ", "ಕುಶಲಕರ್ಮಿ", "ಬೀದಿ ವ್ಯಾಪಾರಿ",
    ),
    "marriage": (
        "marriage", "wedding", "bride", "kalyan", "arundhati", "maithri",
        "moovalur", "remarriage", "ಮದುವೆ", "వివాహ", "திருமண",
    ),
}

SCHEME_DOMAIN_TEXT_HINTS: Dict[str, Tuple[str, ...]] = {
    "pension": ("pension", "old age", "senior", "sandhya suraksha", "social security", "widow"),
    "farmer": ("agriculture", "farmer", "kisan", "raitha", "rythu", "krishi", "dairy", "fisheries", "crop"),
    "student": ("education", "scholarship", "student", "school", "college", "vidyasiri", "means-cum-merit"),
    "unemployed": ("employment", "unemployed", "yuva nidhi", "skill", "kaushal", "training", "livelihoods"),
    "women": ("women", "woman", "girl", "maternity", "matru", "janani", "gruha lakshmi", "shakti", "widow", "sukanya", "beti"),
    "disability": ("disability", "disabled", "divyang"),
    "health": ("health", "healthcare", "medical", "hospital", "ayushman", "aarogyasri", "insurance"),
    "housing": ("housing", "awas", "home"),
    "food": ("food", "anna", "ration", "energy", "ujjwala", "jyothi"),
    "business": ("entrepreneurship", "mudra", "stand-up", "loan", "micro", "vendor", "svanidhi", "vishwakarma", "artisan", "fme"),
    "marriage": ("marriage", "wedding", "arundhati", "maithri", "kalyanamasthu", "moovalur", "remarriage"),
}

BROAD_LOAN_SCHEME_IDS = {"pm-mudra-yojana", "stand-up-india"}


class HybridRetriever:
    def __init__(
        self,
        vector_store: VectorStore = None,
        bm25_retriever: BM25Retriever = None,
    ):
        self.vector_store = vector_store or VectorStore()
        self.bm25_retriever = bm25_retriever or BM25Retriever()
        self.schemes_by_id: Dict[str, Any] = {}

    def initialize_indexes(self, schemes: List[Dict[str, Any]]):
        """Initializes both FAISS vector index and BM25 index from scheme records."""
        self.schemes_by_id = {s["scheme_id"]: s for s in schemes}
        self.vector_store.build_from_schemes(schemes)
        self.bm25_retriever.build_from_schemes(schemes)

    def _sync_from_pool(self, schemes_pool: List[Any]):
        """Ensures in-memory scheme map and BM25 index match the active catalog with full rules."""
        if not schemes_pool:
            return
        pool_dicts = [
            s if isinstance(s, dict) else s.__dict__
            for s in schemes_pool
        ]
        pool_ids = {s.get("scheme_id") for s in pool_dicts}
        # Always keep schemes_by_id updated with full pool records (including rules & metadata)
        self.schemes_by_id = {s["scheme_id"]: s for s in pool_dicts}
        if self.bm25_retriever.corpus_size != len(pool_dicts) or set(self.bm25_retriever.scheme_ids) != pool_ids:
            self.bm25_retriever.build_from_schemes(pool_dicts)

    def retrieve_hybrid(
        self,
        query: str,
        top_k: int = 15,
        vector_weight: float = 0.60,
        bm25_weight: float = 0.40,
    ) -> List[Tuple[str, float]]:
        """
        Combines vector semantic similarity and BM25 lexical scoring.
        Returns:
            List of (scheme_id, hybrid_score)
        """
        vector_results = self.vector_store.search(query, top_k=top_k)
        bm25_results = self.bm25_retriever.search(query, top_k=top_k)

        scores: Dict[str, float] = defaultdict(float)

        for scheme_id, score in vector_results:
            scores[scheme_id] += vector_weight * max(0.0, score)

        for scheme_id, score in bm25_results:
            scores[scheme_id] += bm25_weight * max(0.0, score)

        if not scores and self.schemes_by_id:
            for sid in list(self.schemes_by_id.keys())[:top_k]:
                scores[sid] = 0.1

        sorted_results = sorted(scores.items(), key=lambda x: x[1], reverse=True)
        return sorted_results[:top_k]

    @staticmethod
    def _detect_domains(query: str, profile: UserProfile) -> Set[str]:
        q_lower = (query or "").lower()
        domains: Set[str] = set()
        for domain, kws in DOMAIN_KEYWORDS.items():
            if any(kw in q_lower for kw in kws):
                domains.add(domain)

        # Profile-derived domains
        if profile.occupation == "farmer":
            domains.add("farmer")
        elif profile.occupation == "student" or profile.is_student is True:
            domains.add("student")
        elif profile.occupation == "unemployed":
            domains.add("unemployed")
        elif profile.occupation == "senior_citizen" or (profile.age is not None and profile.age >= 60):
            domains.add("pension")
        elif profile.occupation in ("artisan", "street_vendor", "self_employed"):
            domains.add("business")

        if profile.gender == "female":
            domains.add("women")
        if profile.is_disabled is True:
            domains.add("disability")
        if profile.has_bpl_card is True:
            domains.add("food")
        return domains

    @staticmethod
    def _scheme_domains(scheme: Dict[str, Any]) -> Set[str]:
        blob = " ".join([
            scheme.get("name", "") or "",
            scheme.get("category", "") or "",
            scheme.get("subcategory", "") or "",
            scheme.get("short_description", "") or "",
            " ".join(scheme.get("target_occupations") or []),
        ]).lower()
        matched: Set[str] = set()
        for domain, hints in SCHEME_DOMAIN_TEXT_HINTS.items():
            if any(h in blob for h in hints):
                matched.add(domain)
        return matched

    @staticmethod
    def _enforce_metadata_guards(
        scheme: Dict[str, Any],
        eval_res: SchemeEligibilityResult,
        profile: UserProfile,
    ) -> SchemeEligibilityResult:
        """
        Safety net guaranteeing state, gender, social_category, age, and income metadata
        boundaries are never bypassed even if a scheme lacks an explicit CriterionRule.
        """
        extra_failures: List[CriterionResult] = []
        existing_failed_fields = {fc.field for fc in eval_res.failed_criteria}

        # 1. State boundary
        level = (scheme.get("level") or "").lower()
        s_state = scheme.get("state")
        if level == "state" and s_state and profile.state and "state" not in existing_failed_fields:
            if profile.state.strip().lower() != s_state.strip().lower():
                extra_failures.append(
                    CriterionResult(
                        criterion_id=f"{eval_res.scheme_id}_meta_state",
                        name=f"Resident of {s_state}",
                        field="state",
                        operator=EligibilityOperator.STATE_MATCH,
                        expected_value=s_state,
                        user_value=profile.state,
                        status=EligibilityStatus.FAIL,
                        reason=f"Scheme is restricted to residents of '{s_state}', but user residence is '{profile.state}'.",
                        is_mandatory=True,
                        source_citation=scheme.get("source_title", "Official Scheme Guidelines"),
                    )
                )

        # 2. Gender boundary
        elig_genders = [g.lower() for g in (scheme.get("eligible_genders") or []) if g]
        if elig_genders and "all" not in elig_genders and profile.gender and "gender" not in existing_failed_fields:
            if profile.gender.strip().lower() not in elig_genders:
                extra_failures.append(
                    CriterionResult(
                        criterion_id=f"{eval_res.scheme_id}_meta_gender",
                        name="Eligible Gender",
                        field="gender",
                        operator=EligibilityOperator.IN_LIST,
                        expected_value=elig_genders,
                        user_value=profile.gender,
                        status=EligibilityStatus.FAIL,
                        reason=f"Scheme is limited to {elig_genders}, but applicant gender is '{profile.gender}'.",
                        is_mandatory=True,
                        source_citation=scheme.get("source_title", "Official Scheme Guidelines"),
                    )
                )

        # 3. Social category boundary
        elig_cats = [c.lower() for c in (scheme.get("eligible_categories") or []) if c]
        if elig_cats and "all" not in elig_cats and profile.social_category and "social_category" not in existing_failed_fields:
            user_cat = profile.social_category.strip().lower()
            # Map bc <-> obc equivalence where AP/TN use 'bc'
            normalized_allowed = set(elig_cats)
            if "bc" in normalized_allowed:
                normalized_allowed.add("obc")
            if user_cat not in normalized_allowed:
                extra_failures.append(
                    CriterionResult(
                        criterion_id=f"{eval_res.scheme_id}_meta_category",
                        name="Eligible Social Category",
                        field="social_category",
                        operator=EligibilityOperator.IN_LIST,
                        expected_value=elig_cats,
                        user_value=profile.social_category,
                        status=EligibilityStatus.FAIL,
                        reason=f"Scheme is limited to {elig_cats}, but user category is '{profile.social_category}'.",
                        is_mandatory=True,
                        source_citation=scheme.get("source_title", "Official Scheme Guidelines"),
                    )
                )

        # 4. Age / Income metadata boundaries
        min_age = scheme.get("min_age")
        max_age = scheme.get("max_age")
        if profile.age is not None and "age" not in existing_failed_fields:
            if (min_age is not None and profile.age < min_age) or (max_age is not None and profile.age > max_age):
                extra_failures.append(
                    CriterionResult(
                        criterion_id=f"{eval_res.scheme_id}_meta_age",
                        name="Age Requirement",
                        field="age",
                        operator=EligibilityOperator.INCLUSIVE_RANGE,
                        expected_value=[min_age, max_age],
                        user_value=profile.age,
                        status=EligibilityStatus.FAIL,
                        reason=f"Applicant age {profile.age} is outside allowed age bounds [{min_age}, {max_age}].",
                        is_mandatory=True,
                        source_citation=scheme.get("source_title", "Official Scheme Guidelines"),
                    )
                )

        max_inc = scheme.get("max_income")
        if max_inc is not None and profile.annual_income is not None and "annual_income" not in existing_failed_fields:
            if profile.annual_income > float(max_inc):
                extra_failures.append(
                    CriterionResult(
                        criterion_id=f"{eval_res.scheme_id}_meta_income",
                        name="Income Ceiling",
                        field="annual_income",
                        operator=EligibilityOperator.LESS_THAN_OR_EQUAL,
                        expected_value=max_inc,
                        user_value=profile.annual_income,
                        status=EligibilityStatus.FAIL,
                        reason=f"Annual income {profile.annual_income} exceeds maximum ceiling {max_inc}.",
                        is_mandatory=True,
                        source_citation=scheme.get("source_title", "Official Scheme Guidelines"),
                    )
                )

        if extra_failures:
            eval_res.overall_status = EligibilityStatus.FAIL
            eval_res.mandatory_failed_count += len(extra_failures)
            eval_res.failed_criteria.extend(extra_failures)
            eval_res.criteria_results.extend(extra_failures)
            eval_res.summary_explanation = (
                f"Applicant does not meet {eval_res.mandatory_failed_count} mandatory condition(s) for {eval_res.scheme_name}."
            )

        return eval_res

    @staticmethod
    def _is_irrelevant_unknown(
        scheme: Dict[str, Any],
        eval_res: SchemeEligibilityResult,
        profile: UserProfile,
        query_domains: Set[str],
        hybrid_score: float,
    ) -> bool:
        """Filters out off-topic UNKNOWN schemes that conflict with the user's known role or query intent."""
        s_domains = HybridRetriever._scheme_domains(scheme)
        target_occ = [o.lower() for o in (scheme.get("target_occupations") or []) if o and o.lower() != "all"]
        missing = set(eval_res.missing_attributes)

        # 1. Schemes with zero structured rules should only surface if strongly matched to query/domain
        if "scheme_specific_criteria" in missing:
            if not (s_domains & query_domains) and hybrid_score < 0.42:
                return True

        # 2. Student-specific schemes shouldn't show up for non-students who didn't ask about education
        if (target_occ == ["student"] or "is_student" in missing) and profile.is_student is not True:
            if profile.occupation in ("farmer", "senior_citizen", "unemployed", "homemaker", "artisan", "street_vendor", "salaried", "daily_wager"):
                if "student" not in query_domains:
                    return True

        # 3. Farmer-specific schemes shouldn't show up for non-farmers who didn't ask about farming
        if target_occ == ["farmer"] and profile.occupation not in (None, "farmer") and "farmer" not in query_domains:
            return True

        # 4. Unemployed-specific schemes shouldn't show up for non-unemployed users who didn't ask about jobs
        if target_occ == ["unemployed"] and profile.occupation not in (None, "unemployed") and "unemployed" not in query_domains:
            return True

        # 5. Niche occupation schemes (fisherman/driver/artisan/vendor) shouldn't show up unless relevant
        niche_occs = {"fisherman", "fishery", "driver", "artisan", "street_vendor"}
        if target_occ and set(target_occ).issubset(niche_occs):
            if profile.occupation not in target_occ and not (s_domains & query_domains):
                return True

        # 6. Disability schemes shouldn't show up as UNKNOWN unless user mentioned disability
        if "is_disabled" in missing and profile.is_disabled is not True and "disability" not in query_domains:
            return True

        # 7. Marriage schemes shouldn't show up unless user mentioned marriage
        if "marriage" in s_domains and "marriage" not in query_domains:
            return True

        return False

    def _score_candidate(
        self,
        scheme: Dict[str, Any],
        eval_res: SchemeEligibilityResult,
        hybrid_score: float,
        query: str,
        profile: UserProfile,
        query_domains: Set[str],
    ) -> float:
        score = hybrid_score
        q_lower = (query or "").lower()
        sid = scheme.get("scheme_id", "")

        # 1. Exact scheme name or alias match
        name_lower = (scheme.get("name") or "").lower()
        aliases = [a.lower() for a in (scheme.get("aliases") or []) if a]
        if name_lower and len(name_lower) > 4 and name_lower in q_lower:
            score += 1.50
        elif any(len(a) > 3 and re.search(rf"\b{re.escape(a)}\b", q_lower) for a in aliases):
            score += 1.35

        # 2. Domain alignment between query/profile and scheme
        s_domains = self._scheme_domains(scheme)
        domain_overlap = s_domains & query_domains
        if domain_overlap:
            # Prefer specific domain matches (pension/farmer/student/unemployed/disability) over broad 'women'/'food'
            specific_overlap = domain_overlap - {"women", "food"}
            score += 0.45 + 0.15 * len(specific_overlap)

        # 3. Profile state match
        if profile.state and scheme.get("state"):
            if scheme["state"].strip().lower() == profile.state.strip().lower():
                score += 0.28

        # 4. Target occupation / student / disability / gender / category match
        target_occ = [o.lower() for o in (scheme.get("target_occupations") or [])]
        if profile.occupation and profile.occupation.lower() in target_occ:
            score += 0.45
        if profile.is_student is True and ("student" in target_occ or "student" in s_domains):
            score += 0.35
        if profile.is_disabled is True and "disability" in s_domains:
            score += 0.45

        elig_genders = [g.lower() for g in (scheme.get("eligible_genders") or [])]
        if profile.gender and profile.gender.lower() in elig_genders and "all" not in elig_genders:
            score += 0.25

        elig_cats = [c.lower() for c in (scheme.get("eligible_categories") or [])]
        if profile.social_category and profile.social_category.lower() in elig_cats and "all" not in elig_cats:
            score += 0.25

        # 5. Small tie-breaker for confirmed rule matches
        score += 0.04 * min(eval_res.mandatory_passed_count, 5)

        # 6. Demote generic business loans and marriage schemes when not requested
        if sid in BROAD_LOAN_SCHEME_IDS and "business" not in query_domains:
            score -= 0.65
        if "marriage" in s_domains and "marriage" not in query_domains:
            score -= 0.55

        return score

    def retrieve_and_evaluate(
        self,
        query: str,
        profile: UserProfile,
        schemes_pool: List[Any],
        top_k: int = 8,
    ) -> Dict[str, List[SchemeEligibilityResult]]:
        """
        Scores the full catalog with hybrid retrieval + profile/domain fit,
        evaluates Three-State Eligibility on every active scheme, enforces strict
        metadata guards, and returns the most relevant PASS, UNKNOWN, and FAIL tiers.
        """
        self._sync_from_pool(schemes_pool)
        all_schemes = list(self.schemes_by_id.values()) if self.schemes_by_id else schemes_pool
        total_pool = len(all_schemes)

        # 1. Score all schemes via hybrid retrieval (FAISS + BM25)
        hybrid_candidates = self.retrieve_hybrid(query, top_k=max(total_pool, top_k))
        hybrid_score_map: Dict[str, float] = dict(hybrid_candidates)

        # 2. Detect query + profile domains
        query_domains = self._detect_domains(query, profile)

        # 3. Evaluate Eligibility across ALL schemes and enforce metadata safety guards
        eval_results: List[SchemeEligibilityResult] = []
        scored_eligible: List[Tuple[float, SchemeEligibilityResult]] = []
        scored_unknown: List[Tuple[float, SchemeEligibilityResult]] = []
        scored_ineligible: List[Tuple[float, SchemeEligibilityResult]] = []

        for scheme in all_schemes:
            sid = scheme.get("scheme_id") if isinstance(scheme, dict) else scheme.scheme_id
            h_score = hybrid_score_map.get(sid, 0.0)

            res = EligibilityEngine.evaluate_scheme(scheme, profile)
            if isinstance(scheme, dict):
                res = self._enforce_metadata_guards(scheme, res, profile)

            eval_results.append(res)
            rel_score = self._score_candidate(
                scheme if isinstance(scheme, dict) else scheme.__dict__,
                res,
                h_score,
                query,
                profile,
                query_domains,
            )

            if res.overall_status == EligibilityStatus.PASS:
                scored_eligible.append((rel_score, res))
            elif res.overall_status == EligibilityStatus.UNKNOWN:
                if isinstance(scheme, dict) and self._is_irrelevant_unknown(
                    scheme, res, profile, query_domains, h_score
                ):
                    continue
                scored_unknown.append((rel_score, res))
            elif res.overall_status == EligibilityStatus.FAIL:
                scored_ineligible.append((rel_score, res))

        # 4. Rank within each tier by relevance score first, then criterion counts
        scored_eligible.sort(
            key=lambda item: (round(item[0], 4), item[1].mandatory_passed_count),
            reverse=True,
        )
        scored_unknown.sort(
            key=lambda item: (round(item[0], 4), -len(item[1].missing_attributes), item[1].mandatory_passed_count),
            reverse=True,
        )
        scored_ineligible.sort(
            key=lambda item: (round(item[0], 4), -item[1].mandatory_failed_count),
            reverse=True,
        )

        # Filter out generic off-topic loan/marriage PASS hits when user has strong domain-matched PASS hits
        domain_matched_pass = [
            (sc, r) for sc, r in scored_eligible
            if r.scheme_id not in BROAD_LOAN_SCHEME_IDS and sc >= 0.35
        ]
        if domain_matched_pass and "business" not in query_domains:
            eligible = [
                r for sc, r in scored_eligible
                if r.scheme_id not in BROAD_LOAN_SCHEME_IDS and sc > 0.0
            ][:top_k]
        else:
            eligible = [r for _, r in scored_eligible[:top_k]]

        # Keep only genuinely relevant UNKNOWN candidates, leaving room after PASS results
        unknown_budget = max(3, top_k - len(eligible))
        relevant_unknown = [
            r for sc, r in scored_unknown
            if sc >= 0.30 or not eligible
        ]
        needs_more_info = relevant_unknown[:unknown_budget]
        ineligible = [r for _, r in scored_ineligible[:top_k]]

        return {
            "eligible": eligible,
            "needs_more_info": needs_more_info,
            "ineligible": ineligible,
            "all_evaluated": eval_results,
        }
