"""Resolve correspondence roles and mailbox ownership independently from printed evidence."""
from collections import defaultdict
import re
import unicodedata


EMAIL = re.compile(r"[\w.+%-]+@[\w.-]+\.[A-Za-z]{2,}")
SIGNS = r"\*+|[†‡✉]"
CUE = re.compile(r"^\s*(?P<mark>\*+|[†‡✉])?\s*(?:corresponding\s+authors?\b"
                 r"|correspondence(?:\s+and\s+requests?\s+for\s+materials?)?\s+"
                 r"(?:(?:should|may|can|must)\s+be\s+(?:addressed|sent)\s+to|to)\b"
                 r"|correspondence(?=\s*[:：])|to\s+whom\s+correspondence\s+should\s+be\s+addressed\b"
                 r"|通[讯信]作者)\s*[:：.\-–—]?\s*", re.I)
START = re.compile(r"^\s*(?:\*+|[†‡✉])?\s*(?:correspondence\b|corresponding\s+authors?\b"
                   r"|to\s+whom\s+correspondence\b|通[讯信]作者)", re.I)
PARTS = re.compile(r"\s*(?:[,;，；、&]|\b(?:and|or)\b)\s*", re.I)
NON_PERSON = {"info", "office", "group", "lab", "team", "editor", "support", "contact", "admin"}
STAR_GLYPHS = str.maketrans(dict.fromkeys("∗﹡＊⁎", "*"))
EMAIL_HEADING = re.compile(r"^\s*e[-‐ ]?mails?(?:\s+address(?:es)?)?\s*[:：]\s*", re.I)


def key(text):
    return "".join(c for c in unicodedata.normalize("NFKD", text.casefold()) if c.isalpha())


def name_forms(name):
    words = [key(p) for p in re.split(r"[\s‐‑-]+", name) if key(p)]
    if len(words) < 2:
        return {key(name)}
    given, middle, last = words[0], words[1:-1], words[-1]
    initials = "".join(w[0] for w in words[:-1])
    return {key(name), given+last, given[0]+last, initials+last, initials+last[0],
            given[0]+"".join(middle)+last}


def explicit_names(payload, aliases):
    """Accept complete name lists, with uniqueness checked against the full byline."""
    payload = re.sub(r"[<(]\s*(?:mailto:)?"+EMAIL.pattern+r"\s*[>)]", "", payload, flags=re.I)
    payload = re.sub(r"(?:e[-‐ ]?mail\s*:\s*)?"+EMAIL.pattern, "", payload, flags=re.I)
    items = [p.strip(" .:：()") for p in PARTS.split(payload) if p.strip(" .,;:：()")]
    matches = []
    for item in items:
        names = aliases.get(key(item), set())
        if len(names) != 1:
            return []
        matches.append(next(iter(names)))
    return matches


def stated_owners(payload, aliases):
    """Accept name (address) or address (name) within a single ownership clause."""
    owners = {}
    for clause in PARTS.split(payload):
        for pattern in (r"(?P<name>[^()<>]+?)\s*[<(]\s*(?P<mail>"+EMAIL.pattern+r")\s*[>)]",
                        r"(?P<mail>"+EMAIL.pattern+r")\s*\(\s*(?P<name>[^()]+)\s*\)"):
            match = re.fullmatch(pattern, clause.strip(" .:："), re.I)
            if match:
                names = aliases.get(key(match["name"]), set())
                if len(names) == 1:
                    owners[match["mail"].casefold()] = next(iter(names))
    return owners


def statement_lines(blocks, index):
    first = blocks[index]
    group = [first]
    for b in blocks[index+1:index+5]:
        prev = group[-1]
        if b["kind"] not in ("text", "heading", "correspondence") or first.get("column") != b.get("column"):
            break
        size = max(1, first.get("font_size", 10))
        gap = b["bbox"][1]-prev["bbox"][3]
        if not -0.3*size <= gap <= 1.3*size or abs(b["bbox"][0]-first["bbox"][0]) > 1.8*size:
            break
        group.append(b)
    return group


def address_signature(name, local, same_institution=False):
    """Only two-part address signatures establish a name match without an institution."""
    pieces = [key(s) for s in name.split()]
    if len(pieces) < 2:
        return False
    text = key(local)
    given = pieces[0]
    # Keep compound family names (St. John, van der Meer) in contact addresses.
    last_start = len(pieces)-1
    while last_start > 1 and pieces[last_start-1] in {"st", "de", "del", "van", "von", "der", "da", "dos", "le"}:
        last_start -= 1
    surname = "".join(pieces[last_start:])
    initials = "".join(p[0] for p in pieces[:last_start] if p)
    if text in {given+surname, given[0]+surname, initials+surname, surname+given, surname+initials}:
        return "name_in_address"
    tokens = [key(s) for s in re.split(r"[._-]+", local)]
    if (same_institution and len(tokens) == 2 and tokens[1] == surname and len(tokens[0]) >= 3
            and len(given) >= 3 and tokens[0][:3] == given[:3]):
        return "name_and_institution"
    return None


def institution_matches(email, author, affiliations):
    domain = {label for label in email.split("@")[-1].casefold().split(".") if len(label) > 2
              and label not in {"com", "org", "edu", "gov", "net", "ac"}}
    for unit in affiliations:
        if unit.get("id") not in author.get("affiliation_ids", []):
            continue
        for phrase in re.split(r"[,;()]", unit.get("text", "")):
            words = re.findall(r"[^\W\d_]+", phrase.casefold())
            initials = "".join(w[0] for w in words if w not in {"of", "and", "the", "for"})
            if len(initials) >= 3 and initials in domain:
                return True
    return False


def affiliation_mailboxes(opening, affiliations, by_id):
    """Collect labelled email lists printed inside a specific numbered address footnote."""
    blocks = opening["blocks"]
    starts = {b["id"]: i for i, b in enumerate(blocks)}
    label = re.compile(r"\be[-‐ ]?mail(?:\s+address(?:es)?)?\s*[:：]\s*", re.I)
    for unit in affiliations:
        body = [by_id[i] for i in unit["block_ids"] if i in starts and by_id[i].get("font_size")]
        if not body or not unit.get("marker"):
            continue
        last = body[-1]
        size = last["font_size"]
        lines = [last]
        for b in blocks[starts[last["id"]]+1:starts[last["id"]]+4]:
            if (not b.get("font_size") or abs(b["font_size"]-size) > .16*size or
                    abs(b["bbox"][0]-last["bbox"][0]) > size or
                    not -.2*size <= b["bbox"][1]-lines[-1]["bbox"][3] <= 1.25*size):
                break
            lines.append(b)
        in_list = False
        for b in lines:
            mark = label.search(b["text"])
            if mark:
                in_list = True
            elif not in_list:
                continue
            tail = b["text"][mark.end():] if mark else b["text"]
            if EMAIL.sub("", tail).strip(" .:：,，;；"):
                break
            for address in EMAIL.findall(tail):
                yield address, b["id"], unit


def contact_lists(opening, aliases):
    """Follow a labelled email list across adjacent lines with a hanging indent."""
    blocks = opening["blocks"]
    for i, first in enumerate(blocks):
        heading = EMAIL_HEADING.match(first["text"])
        if not heading or not first.get("font_size"):
            continue
        size = first["font_size"]
        previous = first
        for b in blocks[i:]:
            text = b["text"]
            if b is first:
                text = text[heading.end():]
            elif (b.get("kind") not in ("text", "heading", "correspondence", "affiliation") or
                  abs(b["bbox"][0]-first["bbox"][0]) > 3*size or
                  not -.35*size <= b["bbox"][1]-previous["bbox"][3] <= 1.15*size or
                  not EMAIL.match(text.lstrip())):
                break
            # A new sentence after an address is not an email list continuation.
            residue = re.sub(r"\([^()@]+\)", "", EMAIL.sub("", text))
            if residue.strip(" \t;,，；."):
                break
            owners = stated_owners(text, aliases)
            for address in EMAIL.findall(text):
                yield address, b, owners.get(address.casefold())
            previous = b


def adjacent_marker(note, blocks):
    """A superscript may occupy a separate PDF run just left of its legend."""
    x, y, _, bottom = note["bbox"]
    size = note.get("font_size") or bottom-y
    candidates = [b for b in blocks if re.fullmatch(SIGNS, b["text"].strip().translate(STAR_GLYPHS))
                  and -.1*size <= x-b["bbox"][2] <= 1.2*size
                  and abs((y+bottom-b["bbox"][1]-b["bbox"][3])/2) < .68*size]
    return candidates[0] if len(candidates) == 1 else None


def resolve_correspondence(pages, opening, authors, affiliations, previous_contacts, icons=()):
    if not opening or not authors:
        contacts = [{**c, "author_name": None, "match_basis": "unresolved"}
                    for c in previous_contacts if c.get("email")]
        pages_by_block = {b["id"]: p["page"] for p in pages for b in p["blocks"]} if contacts else {}
        warnings = [{"field": "contacts", "reason": "contact_author_unresolved",
                     "page": next((pages_by_block[i] for i in c.get("block_ids", []) if i in pages_by_block), None),
                     "block_ids": c.get("block_ids", [])} for c in contacts]
        return [], contacts, warnings
    by_id = {b["id"]: b for page in pages for b in page["blocks"]}
    by_name = {a["name"]: a for a in authors}
    roles = defaultdict(list)
    mail = {}
    named = defaultdict(set)
    declared_mail = {}
    address_units = defaultdict(list)
    warnings = []
    aliases = defaultdict(set)
    for a in authors:
        for form in name_forms(a["name"]):
            aliases[form].add(a["name"])

    def add_role(name, basis, ids, **extra):
        if name not in by_name or not ids:
            return
        entry = dict(basis=basis, page=by_id[ids[0]]["page"], block_ids=list(dict.fromkeys(ids)), **extra)
        if entry not in roles[name]:
            roles[name].append(entry)

    def add_mail(address, ids, owner=None, basis=None):
        ident = address.casefold()
        entry = mail.setdefault(ident, {"email": address, "block_ids": [], "author_name": None})
        for bid in ids:
            # The primary email location stays on one physical page.
            if bid not in entry["block_ids"] and (not entry["block_ids"] or
                    by_id[bid]["page"] == by_id[entry["block_ids"][0]]["page"]):
                entry["block_ids"].append(bid)
        if owner in by_name:
            named[ident].add((owner, basis or "printed_owner"))

    for row in previous_contacts:
        ids, name = row.get("block_ids", []), row.get("author_name")
        texts = [by_id[i]["text"] for i in ids]
        if name and (any(START.match(t) or "✉" in t for t in texts)
                     or any(re.fullmatch(r"\s*(?:\*+|†|‡)\s*", t) for t in texts)):
            add_role(name, "contact_note", ids)
        if row.get("email"):
            add_mail(row["email"], ids, name, "contact_note")

    for a in authors:
        if "✉" in a.get("footnote_markers", []):
            add_role(a["name"], "byline_envelope", a["block_ids"])
    for icon in icons:
        add_role(icon["name"], "byline_envelope_icon", icon["block_ids"], bbox=icon["bbox"],
                 template_bbox=icon["template_bbox"], template_block_id=icon["template_block_id"])

    for address, block, owner in contact_lists(opening, aliases):
        add_mail(address, [block["id"]], owner, "printed_owner")
        block["kind"] = "correspondence"
    for address, bid, unit in affiliation_mailboxes(opening, affiliations, by_id):
        add_mail(address, [bid])
        address_units[address.casefold()].append((unit, bid))
    # A star can also mark equal contribution, present addresses or other notes.
    # An alternative legend disqualifies an otherwise ambiguous star.
    star_has_other_meaning = any(
        re.search(r"(?:contribut\w* equally|equal contribut\w*|co[- ]first authors?)", b["text"], re.I)
        or re.match(r"^\s*\*(?!\*)\s*(?:present address|deceased|on leave|currently)", b["text"], re.I)
        for b in opening["blocks"])

    for page in pages:
        if page["page"] < opening["page"]:
            continue
        blocks = page["blocks"]
        for i, b in enumerate(blocks):
            text = b["text"].strip().translate(STAR_GLYPHS)
            if not START.match(text) or b["kind"] not in ("text", "heading", "correspondence", "affiliation"):
                continue
            lines = statement_lines(blocks, i)
            best = None
            matched_cue = None
            for end in range(1, len(lines)+1):
                sentence = " ".join(x["text"].strip() for x in lines[:end]).translate(STAR_GLYPHS)
                cue = CUE.match(sentence)
                if not cue:
                    continue
                if matched_cue is None:
                    matched_cue = (cue, sentence[cue.end():])
                names = explicit_names(sentence[cue.end():], aliases)
                if names and (best is None or len(names) > len(best[0])):
                    best = (names, lines[:end], sentence[cue.end():])
            if matched_cue is None:
                continue
            cue, tail = matched_cue
            # A marker note on the opening page may apply to multiple authors.
            if page["page"] == opening["page"]:
                detached = adjacent_marker(b, blocks) if not cue["mark"] else None
                sign = cue["mark"] or (detached["text"].strip().translate(STAR_GLYPHS) if detached else None)
                ids = ([detached["id"]] if detached else []) + [b["id"]]
                for a in authors:
                    if sign in [m.translate(STAR_GLYPHS) for m in a.get("footnote_markers", [])]:
                        add_role(a["name"], "correspondence_marker", ids)
            if best:
                names, parts, payload = best
                printed = stated_owners(payload, aliases)
                for name in names:
                    add_role(name, "named_statement", [x["id"] for x in parts])
                for part in parts:
                    for address in EMAIL.findall(part["text"]):
                        owner = printed.get(address.casefold(), names[0] if len(names) == 1 else None)
                        add_mail(address, [part["id"]], owner, "named_statement")
            elif not tail.strip(" .:") or EMAIL.search(tail):
                # A bare correspondence label can introduce a mailbox on the next line.
                # Never extend the declaration into prose or a different column.
                for end in range(1, len(lines)+1):
                    parts = lines[:end]
                    sentence = " ".join(x["text"].strip() for x in parts)
                    match = CUE.match(sentence)
                    if not match:
                        continue
                    payload = sentence[match.end():]
                    rest = EMAIL.sub("", payload)
                    rest = re.sub(r"\be[-‐ ]?mails?\b(?:\s+addresses?)?|\b(?:and|or)\b", "", rest, flags=re.I)
                    if rest.strip(" \t.:：;；,，()<>"):
                        break
                    for part in parts:
                        for address in EMAIL.findall(part["text"]):
                            add_mail(address, [part["id"]])
                            declared_mail[address.casefold()] = [p["id"] for p in parts]
            elif tail.strip(" .:") and not EMAIL.search(tail) and not cue["mark"]:
                warnings.append({"field": "corresponding_authors", "reason": "corresponding_author_name_unresolved",
                                 "page": b["page"], "block_ids": [b["id"]]})
            # Some manuscripts print a common star separately before each email
            # immediately under a plural correspondence legend.
            if page["page"] == opening["page"] and not cue["mark"] and not tail.strip():
                for contact in previous_contacts:
                    ids = contact["block_ids"]
                    first = by_id[ids[0]]
                    if not (first["page"] == b["page"] and
                            0 <= first["bbox"][1]-b["bbox"][3] <= 6*b.get("font_size", 10) and
                            abs(first["bbox"][0]-b["bbox"][0]) <= 2*b.get("font_size", 10)):
                        continue
                    sign = re.fullmatch(SIGNS, first["text"].strip())
                    if sign:
                        for a in authors:
                            if sign[0] in a.get("footnote_markers", []):
                                add_role(a["name"], "correspondence_marker", [b["id"], first["id"]])

    for ident, entry in mail.items():
        owners = {name for name, _ in named[ident]}
        basis = "printed_owner"
        if not owners:
            local = ident.split("@")[0]
            if re.fullmatch(r"[^\W\d_]+(?:[._-][^\W\d_]+)*", local) and key(local) not in NON_PERSON:
                signatures = {}
                for n, author in by_name.items():
                    match = address_signature(n, local, institution_matches(ident, author, affiliations))
                    if match:
                        signatures[n] = match
                owners = set(signatures)
                if not owners and ident in address_units and local.isalpha() and len(local) >= 5:
                    surnames = {n for n in by_name if key(n.split()[-1]) == local}
                    if len(surnames) == 1:
                        person = next(iter(surnames))
                        if any(unit["id"] in by_name[person].get("affiliation_ids", [])
                               for unit, _ in address_units[ident]):
                            signatures[person] = "surname_and_affiliation"
                            owners = {person}
                if len(owners) == 1:
                    name, basis = next(iter(signatures.items()))
                    if ident in declared_mail and not roles.get(name) and basis == "name_in_address":
                        add_role(name, "correspondence_email", declared_mail[ident])
                    if not star_has_other_meaning and "*" in by_name[name].get("footnote_markers", []):
                        for unit, bid in address_units[ident]:
                            if unit["id"] in by_name[name].get("affiliation_ids", []):
                                add_role(name, "starred_affiliation_email", [*unit["block_ids"], bid])
                if not owners and len(local) >= 5 and local.isalpha():
                    owners = {n for n,a in by_name.items() if key(n.split()[0]).startswith(key(local))
                              and institution_matches(ident, a, affiliations)}
                    basis = "given_name_and_institution"
                # Do not derive correspondence status merely from an email spelling.
                if len(owners) != 1 or not owners.issubset(roles):
                    owners = set()
        if len(owners) == 1:
            name = next(iter(owners))
            entry.update(author_name=name, match_basis=basis)
        else:
            entry["match_basis"] = "unresolved"
            first = by_id[entry["block_ids"][0]]
            warnings.append({"reason": "contact_author_unresolved", "field": "contacts", "page": first["page"],
                             "block_ids": entry["block_ids"]})

    positions = {bid: i for i, bid in enumerate(by_id)}

    def printed_order(contact):
        address = contact["email"].casefold()
        return min(((positions[i], by_id[i]["text"].casefold().index(address))
                    for i in contact["block_ids"] if address in by_id[i]["text"].casefold()),
                   default=(len(by_id), 0))

    contacts = sorted(mail.values(), key=printed_order)
    associated = {c["author_name"] for c in contacts}
    output = []
    for a in authors:
        name = a["name"]
        if name not in roles or any(row["name"] == name for row in output):
            continue
        evidence = roles[name]
        output.append({"name": name, "block_ids": a["block_ids"], "evidence": evidence})
        if name not in associated:
            contacts.append({"author_name": name, "email": None, "block_ids": evidence[0]["block_ids"]})
    return output, contacts, warnings
