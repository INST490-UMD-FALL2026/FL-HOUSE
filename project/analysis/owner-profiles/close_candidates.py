"""For owner names that did not get exactly one exact match in the Florida corporation file,
searches every company name in that file for exact matches and close spellings (at most two
letters different) and lists them as possible matches without picking one.
"""

from collections import Counter, defaultdict, deque
import math
import re
from pipeline.normalize import classifications, names

VERSION = "public-close-registry-suggestions-v1"
MINIMUM_CORE_LENGTH = 8
MAXIMUM_EDIT_DISTANCE = 2
MINIMUM_SIMILARITY = 0.875
PUBLIC_TYPES = {"business", "government", "other_organization"}


def strip_core(normalized):
    words = normalized.split()
    while words and words[-1] in names.ENTITY_SUFFIXES:
        words.pop()
    return " ".join(words)


def core(value):
    return strip_core(names.match_key(value))


def grams(value):
    return {value[i : i + 3] for i in range(max(0, len(value) - 2))}


def digits(value):
    return tuple(re.findall("\\d+", value))


def edit_distance(a, b, limit=MAXIMUM_EDIT_DISTANCE):
    if abs(len(a) - len(b)) > limit:
        return limit + 1
    cap = limit + 1
    previous = [min(j, cap) for j in range(len(b) + 1)]
    for i, x in enumerate(a, 1):
        current = [cap] * (len(b) + 1)
        current[0] = min(i, cap)
        for j in range(max(1, i - limit), min(len(b), i + limit) + 1):
            current[j] = min(previous[j] + 1, current[j - 1] + 1, previous[j - 1] + (x != b[j - 1]))
        if min(current) > limit:
            return cap
        previous = current
    return min(previous[-1], cap)


class PartitionIndex:
    def __init__(self, queries):
        self.children = [{}]
        self.fail = [0]
        self.output = [set()]
        for i, query in enumerate(queries):
            value = query["core"]
            if len(value) < MINIMUM_CORE_LENGTH:
                continue
            k = min(
                MAXIMUM_EDIT_DISTANCE,
                math.floor((len(value) + MAXIMUM_EDIT_DISTANCE) * (1 - MINIMUM_SIMILARITY) + 1e-09),
            )
            for part in range(k + 1):
                text = value[len(value) * part // (k + 1) : len(value) * (part + 1) // (k + 1)]
                state = 0
                for char in text:
                    if char not in self.children[state]:
                        self.children[state][char] = len(self.children)
                        self.children.append({})
                        self.fail.append(0)
                        self.output.append(set())
                    state = self.children[state][char]
                self.output[state].add(i)
        queue = deque(self.children[0].values())
        while queue:
            state = queue.popleft()
            for char, target in self.children[state].items():
                queue.append(target)
                fallback = self.fail[state]
                while fallback and char not in self.children[fallback]:
                    fallback = self.fail[fallback]
                self.fail[target] = self.children[fallback].get(char, 0)
                self.output[target].update(self.output[self.fail[target]])

    def find(self, text):
        state = 0
        hits = set()
        for char in text:
            while state and char not in self.children[state]:
                state = self.fail[state]
            state = self.children[state].get(char, 0)
            hits.update(self.output[state])
        return hits


def prepare(groups):
    queries = []
    seen = set()
    basis = {
        "business": "explicit_entity_suffix",
        "government": "government_name_pattern",
        "other_organization": "organization_name_pattern",
    }
    for group in groups:
        if set(group) != {"id", "name", "owner_type", "previous_states"}:
            raise ValueError("Unexpected query group fields")
        gid, text, kind = (group["id"], group["name"], group["owner_type"])
        if not isinstance(gid, str) or not re.fullmatch("name_[a-f0-9]{24}", gid) or gid in seen:
            raise ValueError("Invalid or duplicate public group reference")
        if kind not in PUBLIC_TYPES or not isinstance(text, str):
            raise ValueError("Only public organization names may be queried")
        actual, reasons = classifications.owner_type(text)
        if actual != kind or basis[kind] not in reasons:
            raise ValueError("Public name contract mismatch")
        states = group["previous_states"]
        if (
            not isinstance(states, list)
            or not states
            or len(set(states)) != len(states)
            or (not set(states) <= {"unique", "ambiguous", "none", "no_link_observation"})
        ):
            raise ValueError("Invalid previous observation states")
        if set(states) == {"unique"}:
            raise ValueError("Group already has one unique registry match and is out of scope")
        seen.add(gid)
        normalized = names.match_key(text)
        c = core(text)
        queries.append(dict(group, normalized=normalized, core=c, grams=grams(c), digits=digits(c)))
    return queries


def search(groups, records):
    queries = prepare(groups)
    index = PartitionIndex(queries)
    exact_lookup = defaultdict(set)
    tokens = defaultdict(set)
    for i, q in enumerate(queries):
        exact_lookup[q["normalized"]].add(i)
        if len(q["core"]) >= MINIMUM_CORE_LENGTH:
            tokens[tuple(sorted(q["core"].split()))].add(i)
    found = [{"exact": [], "close": []} for _ in queries]
    seen = set()
    scan = Counter()
    statuses = Counter()
    largest_pool = 0
    for record in records:
        if set(record) != {"registry_number", "name", "status", "source_ref"}:
            raise ValueError("Unsupported private registry record")
        doc, text, status = (record["registry_number"], record["name"], record["status"])
        if not isinstance(doc, str) or not re.fullmatch("[A-Za-z0-9]{1,12}", doc) or doc in seen:
            raise ValueError("Invalid or duplicate corporate ID; incomplete registry scan rejected")
        if (
            not isinstance(text, str)
            or not isinstance(status, str)
            or len(status) != 1
            or (not status.isascii())
        ):
            raise ValueError("Invalid registry field contract")
        ref = record["source_ref"]
        if (
            set(ref) != {"member", "row"}
            or not re.fullmatch("cordata[0-9]\\.txt", ref["member"])
            or type(ref["row"]) is not int
            or (ref["row"] < 1)
        ):
            raise ValueError("Invalid corporate source locator")
        seen.add(doc)
        scan["registry_records"] += 1
        statuses[status] += 1
        scan["registry_ids_with_lowercase_preserved"] += doc != doc.upper()
        normalized = names.match_key(text)
        if not normalized:
            scan["normalized_empty_registry_names"] += 1
            continue
        c = strip_core(normalized)
        exact = exact_lookup.get(normalized, set())
        pool = index.find(c) | tokens.get(tuple(sorted(c.split())), set()) | exact
        largest_pool = max(largest_pool, len(pool))
        scan["retrieval_query_record_pairs"] += len(pool)
        candidate_grams = None
        for i in pool:
            q = queries[i]
            method = None
            distance = None
            if i in exact:
                method = "exact_normalized_name"
                score = 1.0
            elif len(q["core"]) < MINIMUM_CORE_LENGTH or len(c) < MINIMUM_CORE_LENGTH:
                continue
            elif q["digits"] != digits(c):
                scan["numeric_guard_pairs_rejected"] += 1
                continue
            elif tuple(sorted(q["core"].split())) == tuple(sorted(c.split())):
                method = "same_core_suffix_variant" if q["core"] == c else "token_order_only"
                score = 1.0
            elif abs(len(c) - len(q["core"])) <= MAXIMUM_EDIT_DISTANCE:
                if candidate_grams is None:
                    candidate_grams = grams(c)
                if (
                    len(q["grams"] & candidate_grams)
                    < max(len(q["grams"]), len(candidate_grams)) - 3 * MAXIMUM_EDIT_DISTANCE
                ):
                    scan["qgram_bound_pairs_rejected"] += 1
                    continue
                scan["bounded_distance_pairs_evaluated"] += 1
                distance = edit_distance(q["core"], c)
                score = 1 - distance / max(len(q["core"]), len(c))
                if distance <= MAXIMUM_EDIT_DISTANCE and score + 1e-12 >= MINIMUM_SIMILARITY:
                    method = "bounded_core_levenshtein"
            if method:
                item = {
                    "registry_number": doc,
                    "registry_status": status,
                    "source_ref": dict(ref),
                    "method": method,
                    "similarity": round(score, 10),
                    "edit_distance": distance,
                    "similarity_is_probability": False,
                    "identity_accepted": False,
                    "numeric_guard_agreement": True,
                    "registry_name_at_field_limit": len(text.strip()) >= 192,
                }
                found[i]["exact" if method == "exact_normalized_name" else "close"].append(item)
    results = []
    conservation = Counter()
    for q, alternatives in zip(queries, found, strict=True):
        for rows in alternatives.values():
            rows.sort(key=lambda r: (-r["similarity"], r["registry_number"]))
        n, c = (len(alternatives["exact"]), len(alternatives["close"]))
        state = (
            "exact_ambiguous_candidates"
            if n > 1
            else "exact_single_candidate"
            if n
            else "close_ambiguous_suggestions"
            if c > 1
            else "close_single_suggestion"
            if c
            else "none_under_declared_rules"
        )
        reasons = ["identity_unvalidated", "previous_" + "_and_".join(sorted(q["previous_states"]))]
        if len(q["core"]) < MINIMUM_CORE_LENGTH:
            reasons.append("close_rule_disabled_short_core")
        if len(q["name"].strip()) >= 30:
            reasons.append("at_or_above_observed_NAL_30_character_width_possible_truncation")
        if not n:
            reasons.append("no_exact_normalized_candidate_in_complete_retained_registry")
        if not c:
            reasons.append("no_close_candidate_under_bounded_rules_not_proof_of_absence")
        if n > 1 or c > 1:
            reasons.append("alternatives_retained_no_winner_selected")
        conservation[state] += 1
        results.append(
            {
                "group_id": q["id"],
                "approved_name": q["name"],
                "owner_type": q["owner_type"],
                "previous_states": sorted(q["previous_states"]),
                "suggestion_state": state,
                "reason_codes": reasons,
                "exact_candidates": alternatives["exact"],
                "close_suggestions": alternatives["close"],
                "next_evidence": "Next step: check the full county source records and corporate "
                "filings; no match has been confirmed and no one has been "
                "contacted",
            }
        )
    assert sum(conservation.values()) == len(queries)
    return {
        "schema_version": VERSION,
        "normalization_version": names.RULES_VERSION,
        "classification_version": classifications.VERSION,
        "rules": {
            "minimum_core_length_for_close": MINIMUM_CORE_LENGTH,
            "maximum_edit_distance": MAXIMUM_EDIT_DISTANCE,
            "minimum_similarity": MINIMUM_SIMILARITY,
            "score": "1 - Levenshtein(core_query,core_registry)/max_length; token-order/same-core "
            "alternatives score 1 separately",
            "core": "Standard name cleaning plus removal of a trailing company suffix only",
            "numeric_guard": "Close matches must contain the same numbers in the same order",
            "all_statuses": True,
            "candidate_limit": None,
            "acceptance": "The closest name is never picked automatically as a match",
        },
        "census": dict(scan)
        | {
            "status_counts": dict(sorted(statuses.items())),
            "distinct_corporate_ids": len(seen),
            "largest_retrieval_query_pool": largest_pool,
        },
        "cohort_count": len(queries),
        "state_counts": dict(sorted(conservation.items())),
        "groups": results,
        "limits": [
            "Finds every match under the stated rules (exact, small spelling edits, word order), "
            "but not every name that refers to the same real company",
            "Short name cores, digit changes, more than 2 edits and long expansions of cut-off "
            "names are left out of close matching on purpose",
            "Score is text similarity, not confidence, probability or identity; common words and "
            "suffix variants can describe unrelated companies",
            "The quarterly registry snapshot is not current registration status; inactive records "
            "are kept, never quietly preferred or removed",
            "Only names already on the public list are shown; registry names, addresses, officers "
            "and private name keys are not",
            "No main links, groups, categories or released data are changed",
        ],
    }
