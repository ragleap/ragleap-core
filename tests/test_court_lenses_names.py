"""Persona lenses (#2190): no real person is named in the lens source, its docs page or its tests. Lenses are data; a lens built from a real
person's works lives in a reviewed registry, never in this code. The list below holds 75 well known scientists, philosophers, writers and
political leaders, written in rot13 so that this file passes its own scan."""
import codecs
import pathlib
import re

ROOT = pathlib.Path(__file__).resolve().parent.parent
ENCODED = (
    "Nyoreg Rvafgrva|Puneyrf Qnejva|Vfnnp Arjgba|Znevr Phevr|Evpuneq Srlazna|Nevfgbgyr|Cyngb|Fbpengrf|Tnyvyrb Tnyvyrv|Wbunaarf Xrcyre|"
    "Avpbynhf Pbcreavphf|Jvyyvnz Funxrfcrner|Yrb Gbyfgbl|Slbqbe Qbfgbrifxl|Sevrqevpu Avrgmfpur|Vzznahry Xnag|Urtry|Erar Qrfpnegrf|"
    "Onehpu Fcvabmn|Tbggsevrq Yrvoavm|Ybhvf Cnfgrhe|Zvpunry Snenqnl|Wnzrf Pyrex Znkjryy|Avxbyn Grfyn|Nyna Ghevat|Nqn Ybirynpr|"
    "Pney Sevrqevpu Tnhff|Yrbauneq Rhyre|Avryf Obue|Jreare Urvfraoret|Fgrcura Unjxvat|Ancbyrba Obancnegr|Noenunz Yvapbya|Jvafgba Puhepuvyy|"
    "Znungzn Tnaquv|Aryfba Znaqryn|Pbashpvhf|Fvtzhaq Serhq|Xney Znek|Qnivq Uhzr|Ibygnver|Wrna-Wnpdhrf Ebhffrnh|Tbrgur|Puneyrf Qvpxraf|"
    "Wnar Nhfgra|Znex Gjnva|Senam Xnsxn|Rearfg Urzvatjnl|Ivetvavn Jbbys|Trbetr Bejryy|Tertbe Zraqry|Pney Yvaanrhf|Nyrknaqre iba Uhzobyqg|"
    "Wbua Wnzrf Nhqhoba|Nyserq Ehffry Jnyynpr|Urael Qnivq Gubernh|Wnar Tbbqnyy|Qnivq Nggraobebhtu|Enpury Pnefba|Trbetr Jnfuvatgba|"
    "Gubznf Wrssrefba|Whyvhf Pnrfne|Pyrbcngen|Clguntbenf|Nepuvzrqrf|Rhpyvq|Uvccbpengrf|Nivpraan|Yrbaneqb qn Ivapv|Syberapr Avtugvatnyr|"
    "Gubznf Rqvfba|Orawnzva Senaxyva|Fvzbar qr Ornhibve|Wbua Fghneg Zvyy|Nqnz Fzvgu"
)
NAMES = codecs.decode(ENCODED, "rot13").split("|")
# A surname alone also counts when it has at least 6 letters and is not an everyday word, a bird or a place (rot13 too).
COMMON = set(codecs.decode("jnyynpr|pnefba|jnfuvatgba|wrssrefba|avtugvatnyr|senaxyva|yvapbya|znkjryy", "rot13").split("|"))
SURNAMES = sorted({n.split()[-1] for n in NAMES if " " in n and len(n.split()[-1]) >= 6 and n.split()[-1].lower() not in COMMON})
PATTERN = re.compile(r"\b(?:" + "|".join(re.escape(n) for n in sorted(set(NAMES) | set(SURNAMES), key=len, reverse=True)) + r")\b", re.IGNORECASE)


def files():
    found = [ROOT / "core" / "court" / "lenses.py"]
    found += sorted((ROOT / "tests").glob("test_court_lenses*.py"))
    found += sorted((ROOT / "docs").glob("court-lenses*.md"))
    return found


def real_names(text):
    return sorted({m.group(0) for m in PATTERN.finditer(text)})


def test_the_list_holds_enough_names_and_decodes_to_real_words():
    assert len(NAMES) == len(set(NAMES)) == 75
    assert all(re.fullmatch(r"[A-Za-z][A-Za-z .-]+", n) for n in NAMES)
    assert len(SURNAMES) >= 30


def test_the_scanner_finds_a_planted_name():
    for name in (NAMES[0], NAMES[-1], NAMES[0].upper(), NAMES[0].split()[-1], "Ada " + NAMES[25].split()[-1]):
        assert real_names(f"a lens built from {name}'s works") != [], name
    assert real_names("the fictional naturalist Ada Thornwood") == []
    assert real_names(NAMES[0].split()[-1] + "ian") == []                                    # a word boundary is needed


def test_the_lens_source_docs_and_tests_name_no_real_person():
    scanned = files()
    assert scanned[0].exists() and ROOT / "docs" / "court-lenses.md" in scanned and pathlib.Path(__file__).resolve() in scanned
    assert len(scanned) >= 6
    for path in scanned:
        text = path.read_text()
        assert real_names(text) == [], (path.name, real_names(text))
        assert codecs.encode(text, "rot13") != text                                           # the file was read, not skipped
