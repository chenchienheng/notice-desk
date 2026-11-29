"""Select source-local study evidence from passages already admitted by the reader."""
import re


def pattern(expression):
    return re.compile(expression, re.IGNORECASE)


# Look for assertions about coverage or uncertainty. A vocabulary item by
# itself (including a quoted heading or a form field) is not an assertion.
UNTESTED = pattern(
    r"\b(?:untested|unmeasured|unexamined|unevaluated|unobserved conditions|unexplored|unverified|"
    r"(?:remain(?:s|ed)?|(?:is|are|was|were)(?: still)?) (?:an? )?(?:open question|unclear|unknown|uncertain|unresolved)|"
    r"(?:uncertainty|doubt) (?:remains?|persists?)|(?:remains?|remained) to be (?:seen|determined|tested|verified)|"
    r"(?:has|have|had) (?:yet|still) to be (?:tested|assessed|verified|established|measured)|"
    r"(?:has|have|had) (?:not|never) (?:yet )?been (?:tested|assessed|explored|verified|established|measured)|"
    r"(?:not|never) (?:represented|investigated|studied|available|part of (?:the|this) (?:sample|study|evaluation))|"
    r"(?:not|never) (?:been )?(?:established|validated|investigated|examined|available)|"
    r"(?:not|never) (?:designed|intended|powered) to|(?:were|was) (?:absent|missing|excluded) from|"
    r"(?:can|could) (?:say|tell us) (?:nothing|little) about|"
    r"(?:cannot|can['’]t|could not|unable to) (?:yet )?(?:be (?:general[izs]ed|assessed|inferred|established|determined|verified|extrapolated)|determine|establish|infer|rule out|distinguish|separate|general[izs]e|extrapolate|say|tell|assess|confirm)|"
    r"(?:did not|didn['’]t|never|not)(?: directly| independently| separately| yet)? "
    r"(?:test|assess|measure|evaluate|include|examine|sample|collect|study|record|cover|capture|verify|establish|support|represent|extend|general[izs]|apply)\w*|"
    r"(?:no|neither) [\w -]{1,75}? (?:was|were|had been) (?:tested|sampled|included|examined|collected|evaluated|recorded|available)|"
    r"(?:outside|beyond) the (?:scope|reach) of|(?:may|might) not (?:extend|apply|hold|general[izs]e)|"
    r"(?:lack of|absence of) (?:data|evidence|a control|replication|measurements)|small sample(?: size)?|"
    r"(?:no|without) (?:data|evidence|measurements|observations|tests|trials|information) (?:on|from|for|about|outside|beyond))\b"
)
# An ordinary trial verb can take its object before the condition ("put
# the rig through ..."). Keep the literal wording, including that object.
TRIAL_GAP = pattern(
    r"\b(?:never|did not|didn['’]t|have not|haven['’]t|has not|hasn['’]t|had not|hadn['’]t)"
    r"(?: actually| even| once| yet| directly)? (?:tr(?:y|ied)|trial(?:ed|led)?|"
    r"check(?:ed)?|experiment(?:ed)?|subject(?:ed)?|expos(?:e|ed)|test(?:ed)?)\b"
    r"[^.!?;]{0,100}\b[\w-]+|"
    r"\b(?:never|did not|didn['’]t) (?:run|ran|put) (?!out of\b)[^.;!?]{1,60}? "
    r"(?:on|under|through|in|at|outside|during|with|against)\b|"
    r"\b(?:not|never)(?: yet)? (?:been )?(?:tried|run|trialed|trialled|put to the test)\b"
)
OPEN_QUESTION = pattern(
    r"\b(?:(?:(?:do|does|did) not|don['’]t|doesn['’]t|didn['’]t) know|"
    r"(?:can['’]t|cannot|couldn['’]t|could not) (?:tell|say|predict)|"
    r"(?:have|has|had) no (?:idea|way (?:of knowing|to (?:know|tell)))|"
    r"(?:is|are|was|were) (?:still )?unsure|"
    r"(?:aren['’]t|weren['’]t|not) sure|(?:hard|too early) to (?:know|tell|say)|"
    r"(?:anyone|anybody)['’]s guess|nobody knows|no one knows)"
    r"[, ]+(?:yet )?(?:whether|if|how|what|which)\b|"
    r"\b(?:whether|how|what)\b[^.;!?]{1,115}\b(?:is|remains) (?:unclear|unknown|anyone['’]s guess|an open question)\b"
)
LIMIT_ASSERTION = pattern(
    r"\b(?:a |one |the (?:main |principal )?)?(?:limitation|caveat) (?:is|was|concerns|arises|stems)\b|"
    r"^\s*(?:limitations?|caveats?|uncertainty)\s*[:—–-]\s*\w|"
    r"\b(?:limited|restricted|confined) to\b|\bonly (?:sampled|studied|tested|enrolled|assessed)\b"
)
ROLE_WORD = r"(?:limitations?|limits?|caveats?|uncertainty|unknown|untested|restricted|findings?|results?)"
META = pattern(
    r"""\b(?:word|phrase|example|term|label|field|caption|heading|button|column|placeholder)\s*(?:(?:called|named|labelled|labeled|reads|says|is)\s*)?[:=]?\s*(?:"[^"\n]{1,110}"|“[^”\n]{1,110}”|‘[^’\n]{1,110}’|'[^'\n]{1,110}')|"""
    rf"""["'‘’“”]{ROLE_WORD}["'‘’“”]|"""
    rf"\b(?:the (?:word|term|label|heading|field|column)|(?:a |the )?(?:field|column|button) (?:called|named|marked|labelled|labeled))\s+{ROLE_WORD}\b|"
    rf"\b{ROLE_WORD} (?:column|field|button|placeholder|label|heading)\b"
)
NO_LIMIT = pattern(r"\b(?:no|without|did not (?:report|identify)|didn['’]t (?:report|identify)) (?:any |known |stated |reported |specific )*(?:limitations?|caveats?)\b")
STUDY_UNIT = r"(?:data(?:set)?s?|observations?|measurements?|readings?|samples?|specimens?|participants?|cohorts?|records?|cases?|sites?|stations?|experiments?|tests?|trials?|runs?|evaluations?|analys[ie]s|comparisons?|surveys?|stud(?:y|ies)|results?|findings?)"
SCOPE = pattern(
    rf"\b{STUDY_UNIT}\b[^.;]{{0,45}}?\b(?:covered|included|represented|used|concerned|dealt with)\b[^.;]{{1,75}}?\b(?:alone|only|exclusively)\b|"
    rf"\b{STUDY_UNIT}\b.{{0,80}}?\b(?:limited|restricted|confined|drawn|collected|recorded|made|gathered|taken|sampled|sourced|obtained|conducted|performed|carried out|came|originate[ds]?) (?:to|from|at|in|on|under|during|between|within)\b|"
    rf"\b(?:all|every|each|both)\b[^.;]{{0,75}}?\b(?:came from|used|shared|took place|were from|was from|ran on|had the same|belonged to|"
    rf"(?:were|was) (?:taken|made|collected|recorded|gathered|obtained|held|conducted|performed|run|tested|measured|drawn|carried out))\b|"
    rf"\b(?:only|solely|exclusively) (?:at|in|on|for|from|during|under|within|among|when|if|while|after|before)\b|"
    rf"\b(?:sampled|drawn|taken|collected|sourced|recruited|enrolled|tested|studied|evaluated|examined|measured|conducted|ran|covered|included|used)\s+(?:only |exclusively |solely )\b|"
    rf"\b(?:sampled|collected|ran|conducted|tested|trained|evaluated|recruited)\b.{{0,65}}?\b(?:a single|one|the same|one of|just one)\b|"
    rf"\b(?:a single|one|the same) [\w-]+ (?:site|location|season|region|facility|dataset|cohort|platform)\b|"
    rf"\b(?:held|kept|remained) (?:fixed|constant)\b|\bunder (?:fixed|controlled|laboratory|simulated|ideal) conditions\b|"
    rf"\b(?:sample|cohort|dataset|study population|experiment|evaluation) (?:comprised|consisted of|included|covered|used|focused on)\b"
)
COUNT = pattern(
    rf"\b(?:[\d,]+|one|two|three|four|five|six|seven|eight|nine|ten|a single)\s+"
    rf"(?:[\w-]+\s+){{0,2}}(?:{STUDY_UNIT}|people|volunteers?|respondents?|facilities|locations?|seasons?)\b"
)
CHANGE = pattern(
    r"\b(?:increased|decreased|improved|outperformed|underperformed|reduced|declined|dropped|fell|rose|grew|"
    r"outweighed|doubled|halved|unchanged|higher|lower|faster|slower|better|worse|fewer|"
    r"more accurate|less accurate|smaller than|larger than|"
    r"no (?:significant |detectable |measurable )?(?:change|difference|effect|improvement))\b"
)
RESULT = pattern(
    r"\b(?:(?:we|authors?|team|researchers?|study|analysis|results?|findings?) (?:found|observed|showed|reported|indicated|revealed|demonstrated)|"
    r"(?:found|observed|showed|reported) that|(?:was|were) (?:associated|correlated) with|"
    r"(?:yielded|achieved|averaged|reached|attained) (?:an? |up to |about )?[\d.,]+|"
    r"(?:median|mean|average|accuracy|rate|error|duration|latency|throughput|precision|recall)\b[^;,.!?]{0,42} (?:was|were|of) [\d.,]+|"
    r"from [\d.,]+(?:\s*[%\w/-]+){0,2}\s+to [\d.,]+|[\d.]+\s*%?\s*(?:vs\.?|versus)\s*[\d.]+)\b"
)
# Two reported quantities with a comparison are evidence even if the paper
# uses a domain-specific outcome verb (e.g. a latch "caught" a parcel).
QUANTITY = r"(?:\d+(?:[.,]\d+)?(?:\s*%|/\d+)?|one|two|three|four|five|six|seven|eight|nine|ten)"
PAIRED = pattern(
    rf"\b{QUANTITY}[^;!?]{{0,85}}?\b(?:versus|vs\.?|compared (?:with|to)|against|whereas|while|instead of|as (?:against|opposed to))\s+[^;!?]{{0,65}}?\b{QUANTITY}\b|"
    rf"\b{QUANTITY} (?:out of|of|in) (?:the )?{QUANTITY}\b[^;!?]{{0,100}}?\b{QUANTITY} (?:out of|of|in) (?:the )?{QUANTITY}\b|"
    rf"\b{QUANTITY}[^;!?]{{0,45}}?\band\s+{QUANTITY}[^;!?]{{0,35}}?\brespectively\b"
)
# A paired measurement needs an observed basis and named comparison
# conditions. Two durations in an itinerary or procedure do not supply these.
MEASUREMENT = pattern(
    rf"\b{QUANTITY}\s*(?P<unit>milliseconds?|seconds?|minutes?|hours?|ms|secs?|mins?|hrs?|"
    r"millimet(?:er|re)s?|centimet(?:er|re)s?|met(?:er|re)s?|mm|cm|kilograms?|grams?|kg|mg|percent|%)(?!\w)"
)
CONDITIONS = pattern(
    r"\bwith(?:out)?\b[^;!?]{1,130}\bwith(?:out)?\b|"
    r"\bacross (?:the |both |two |experimental |test )*(?:conditions|configurations|settings|groups)\b|"
    r"\b(under|using|on|in)\b[^;!?]{1,80}\band\b[^;!?]{0,55}\b\1\b"
)
OBSERVED_BASIS = pattern(r"\b(?:median|mean|average|typical(?:ly)?|measured|recorded|observed|timed|clocked|trials?|tried|experiments?|tested)\b")
OBSERVED_VERB = pattern(r"\b(?:took|lasted|required|needed|was|were|averaged|measured|recorded|clocked)\b")
FORECAST = pattern(r"\b(?:predict(?:s|ed|ion)?|project(?:s|ed|ion)|expect(?:s|ed|ation)?|forecast(?:s|ed)?|anticipat(?:e|ed|es)|estimated (?:future|next)|should (?:take|last))\b")
PARTICIPATION = pattern(
    r"\b(?:\d+|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|a dozen)\s+"
    r"(?:[\w-]+ ){0,2}(?:people|students|staff|adults|participants|users|volunteers|assistants|apprentices|[\w-]+(?:ers|ors|ists|ians|ees))\s+"
    r"(?:each |all )?(?:tried|tested|used|evaluated|compared|operated)\b[^.;!?]{1,110}"
    r"\b(?:at|in|inside|on) (?:one|a single|the same|a shared)\s+[\w-]+"
)


def matched_measurements(sentence):
    if not CONDITIONS.search(sentence):
        return False
    units = set()
    for measurement in MEASUREMENT.finditer(sentence):
        unit = measurement['unit'].casefold()
        if unit != 'ms':
            unit = unit.removesuffix('s')
        if unit in units:
            return True
        units.add(unit)
    return False


MEASURED = pattern(
    r"\b(?:measured|recorded|observed|averaged|peaked at|totalled|totaled|reached)\b"
    r"[^;.!?]{0,72}?\b\d+(?:[.,]\d+)?\s*(?:%|percent\b|mm\b|cm\b|km\b|ms\b|m/s\b|seconds?\b|minutes?\b|degrees?\b|kilograms?\b|grams?\b|times (?:as|per)\b)"
)
SETUP = pattern(r"\b(?:set (?:to|at)|calibrated|to calibrate|prepared|to prepare|to set|scheduled|assigned|planned|setup|set-up)\b")
FUTURE = pattern(r"\b(?:will|would|could|might|may|plan(?:s|ned)? to|aim(?:s|ed)? to|hypothesi[sz]e[sd]?|whether|target of|to (?:determine|assess) if)\b")
SETTING = pattern(r"\b(?:under|within|among|during|only|restricted|limited|confined)\b")
MATERIAL_SCOPE = pattern(
    rf"\b(?:all|every|entire|single|only|exclusively|solely|fixed|constant|same)\b|"
    rf"\b(?:from|at|across|for|within|during|over|under|in) (?:the |an? )?(?:[\d,]+|one|two|three|four|five|six|seven|eight|nine|ten)\b"
)
STUDY_SCOPE = pattern(
    rf"\b(?:study|experiment|trial|sampling|evaluation|testing|survey|fieldwork|collection|sampling campaign)\b"
    rf"[^.;]{{0,70}}?\b(?:took place|covered|spanned|ran|lasted|focused on|used|enrolled|included|recruited)\b|"
    rf"\b(?:we|researchers|team) (?:collected|sampled|recruited|enrolled|tested|evaluated|surveyed|examined)\b"
    rf"[^.;]{{0,90}}?\b(?:from|at|in|during|under|across|between|within|over)\b|"
    rf"\bonly\b[^.;]{{1,65}}?\b(?:were|was) (?:tested|sampled|enrolled|measured|included|examined|represented)\b"
)
SCHEDULE = pattern(
    r"\b(?:submission|registration|application|attendance) (?:deadline|cutoff|window)|"
    r"\b(?:deadline|cutoff) (?:was |is |has been )?(?:moved|extended|revised|set)|"
    r"\b(?:meeting|class|seminar|session|registration) (?:opens?|closes?|starts?|ends?|begins?) (?:at|on)\b"
)
CLAUSE_BREAK = pattern(r";\s*|,\s+(?=(?:but|yet|whereas|although|while|however)\b)|\s+(?=(?:although|whereas|but)\b)")


def section_kind(heading):
    name = heading.strip("# :\t").casefold()
    if re.fullmatch(r"(?:(?:study|research) )?(?:limitations?(?: and future (?:work|research))?|caveats?)", name):
        return "limitation"
    if re.fullmatch(r"(?:(?:key|main|study) )?(?:findings?|results?|outcomes?|conclusions?)(?: and discussion)?", name):
        return "finding"
    return ""


def study_evidence(passages, sections, reject):
    """Rank separately within one source. Keep complete admitted sentences as citations."""
    groups = {role: [] for role in ("finding", "sample/context", "limitation")}
    seen = set()
    last_trial = -2
    for ordinal, (locator, sentence) in enumerate(passages):
        if not sentence.strip() or reject(sentence) or SCHEDULE.search(sentence) or (locator, sentence) in seen:
            continue
        seen.add((locator, sentence))
        heading = sections.get(locator, "") or locator.strip("/").split("/")[-1]
        section = section_kind(heading)
        scores = dict.fromkeys(groups, 0)
        previous_trial = last_trial == ordinal - 1
        if PARTICIPATION.search(sentence) and not (FUTURE.search(sentence) or FORECAST.search(sentence)):
            last_trial = ordinal
        paired_units = matched_measurements(sentence)
        projected_pair = paired_units and bool(FORECAST.search(sentence) or FUTURE.search(sentence))
        for clause in CLAUSE_BREAK.split(sentence):
            meta = bool(META.search(clause) or NO_LIMIT.search(clause))
            clause = NO_LIMIT.sub("", META.sub("", clause))
            has_gap = bool(UNTESTED.search(clause) or TRIAL_GAP.search(clause) or OPEN_QUESTION.search(clause))
            explicit = bool(LIMIT_ASSERTION.search(clause))
            bounded = bool(SCOPE.search(clause) or STUDY_SCOPE.search(clause) or PARTICIPATION.search(clause))
            count = bool(COUNT.search(clause))
            substantive = len(clause.split()) >= 4 and "?" not in clause
            if substantive:
                limitation = 5 if has_gap else 4 if explicit else 2 if section == "limitation" and not meta else 0
                scores["limitation"] = max(scores["limitation"], limitation)
            if (bounded or count) and not has_gap and not FUTURE.search(clause):
                context = 5 + 2 * bool(MATERIAL_SCOPE.search(clause)) if bounded else 1
                scores["sample/context"] = max(scores["sample/context"], context)
            if not substantive or has_gap or projected_pair or FUTURE.search(clause):
                continue
            reported = bool(RESULT.search(clause))
            changed = bool(CHANGE.search(clause))
            measured = bool(MEASURED.search(clause)) and not SETUP.search(clause)
            if reported or changed or measured or (section == "finding" and not meta):
                finding = 1 + 4 * reported + 3 * changed + measured + 2 * bool(re.search(r"\d", clause))
                scores["finding"] = max(scores["finding"], finding)
                if changed and SETTING.search(clause):
                    scores["sample/context"] = max(scores["sample/context"], 3)
        # Comparisons can cross a clause boundary ("whereas ..."). Keep the
        # original sentence intact and exclude prospective or untested pairs.
        measured_contrast = (paired_units and OBSERVED_VERB.search(sentence)
                             and (section == "finding" or previous_trial or OBSERVED_BASIS.search(sentence)))
        if ((PAIRED.search(sentence) or measured_contrast) and not projected_pair
                and not FUTURE.search(sentence) and not UNTESTED.search(sentence) and not SETUP.search(sentence)):
            scores["finding"] = max(10, scores["finding"])
        for role, score in scores.items():
            if score:
                groups[role].append((-score, ordinal, locator, sentence))
    selected = []
    for role, candidates in groups.items():
        used = set()
        for _, _, locator, sentence in sorted(candidates):
            if sentence.casefold() in used:
                continue
            selected.append({"role": role, "locator": locator, "quote": sentence})
            used.add(sentence.casefold())
            if len(used) == 4:
                break
    return selected
