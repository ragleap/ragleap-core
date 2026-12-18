"""The optional number step of the WER normalizer (issue #754)."""
import json
import pathlib
import sys
import unicodedata
import wave

import pytest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "src"))
from ragleap_voice.bench import (
    cer,
    environment_info,
    load_manifest,
    normalize,
    normalizer_version,
    run_stt,
    summarize,
    wer,
    write_results,
)

# benchmarks/stt-neutral-10s: the ground truth, and how an engine that writes digits
# would transcribe the same audio
NEUTRAL_REF = ("Please schedule a callback for tomorrow at three fifteen. Order number four "
               "seven two nine, total due one hundred twenty dollars.")
NEUTRAL_HYP = ("Please schedule a callback for tomorrow at 3:15. Order number 4729, "
               "total due 120 dollars.")


def test_default_is_unchanged():
    """Published numbers were measured without the step, so it stays off by default."""
    assert normalizer_version() == "1"
    assert normalize("four seven two nine") == "four seven two nine"
    assert normalize("4,729") == "4 729"
    assert normalize("kırk iki") == "kırk iki"
    assert normalize("birinci") == "birinci"
    assert wer(NEUTRAL_REF, NEUTRAL_HYP) == pytest.approx(9 / 21)


def test_version_names_the_number_step():
    assert normalizer_version(numbers=True) == "1+numbers-en.1"


def test_stt_neutral_10s_example():
    assert normalize(NEUTRAL_REF, numbers=True) == (
        "please schedule a callback for tomorrow at 3 15 order number 4729 total due 120 dollars")
    assert wer(NEUTRAL_REF, NEUTRAL_HYP, numbers=True) == 0
    assert cer(NEUTRAL_REF, NEUTRAL_HYP, numbers=True) == 0



def test_spanish_number_words_and_metrics():
    # Cardinal forms and combinations follow RAE's numeral reference and
    # CLDR's Spanish RBNF data; no external word list is bundled at runtime.
    # https://www.rae.es/diccionario-estudiante/docs/numerales.pdf
    # https://dle.rae.es/millardo
    # https://dle.rae.es/bill%C3%B3n
    # https://dle.rae.es/trill%C3%B3n
    # https://dle.rae.es/cuatrill%C3%B3n
    # https://github.com/unicode-org/cldr/blob/main/common/rbnf/es.xml
    examples = [
        ("cero", "0"),
        ("uno", "1"),
        ("dos", "2"),
        ("tres", "3"),
        ("cuatro", "4"),
        ("cinco", "5"),
        ("seis", "6"),
        ("siete", "7"),
        ("ocho", "8"),
        ("nueve", "9"),
        ("diez", "10"),
        ("once", "11"),
        ("doce", "12"),
        ("trece", "13"),
        ("catorce", "14"),
        ("quince", "15"),
        ("dieciséis", "16"),
        ("diecisiete", "17"),
        ("dieciocho", "18"),
        ("diecinueve", "19"),
        ("veinte", "20"),
        ("veintiuno", "21"),
        ("veintidós", "22"),
        ("veintitrés", "23"),
        ("veinticuatro", "24"),
        ("veinticinco", "25"),
        ("veintiséis", "26"),
        ("veintisiete", "27"),
        ("veintiocho", "28"),
        ("veintinueve", "29"),
        ("treinta", "30"),
        ("treinta y uno", "31"),
        ("cuarenta", "40"),
        ("cincuenta", "50"),
        ("sesenta", "60"),
        ("setenta", "70"),
        ("ochenta", "80"),
        ("noventa", "90"),
        ("noventa y nueve", "99"),
        ("cien", "100"),
        ("ciento uno", "101"),
        ("ciento dieciséis", "116"),
        ("ciento veintidós", "122"),
        ("doscientos treinta y cuatro", "234"),
        ("trescientos", "300"),
        ("cuatrocientos", "400"),
        ("quinientos", "500"),
        ("seiscientos", "600"),
        ("setecientos", "700"),
        ("ochocientos", "800"),
        ("novecientos", "900"),
        ("novecientos noventa y nueve", "999"),
        ("mil", "1000"),
        ("mil uno", "1001"),
        ("veintiún mil", "21000"),
        ("treinta y un mil", "31000"),
        ("ciento un mil", "101000"),
        ("dos mil veintiséis", "2026"),
        ("un millón", "1000000"),
        ("veintiún millones", "21000000"),
        ("treinta y un millones", "31000000"),
        ("ciento un millones", "101000000"),
        ("un billón", "1000000000000"),
        ("un trillón", "1000000000000000000"),
        ("un cuatrillón", "1000000000000000000000000"),
        ("un millón doscientos treinta y cuatro mil quinientos sesenta y siete",
         "1234567"),
        ("mil millones", "1000000000"),
        ("un millardo", "1000000000"),
        ("dos billones tres mil millones cuatro millones cinco mil seis",
         "2003004005006"),
        ("dos mil tres millones", "2003000000"),
        ("dos mil tres millones cuatro mil cinco", "2003004005"),
        ("veintiún mil dos millones", "21002000000"),
        ("uno dos tres", "123"),  # Unit words spoken digit by digit.
        ("TOTAL: treinta y dos", "total 32"),
        ("VEINTIDÓS", "22"),
    ]
    for text, expected in examples:
        assert normalize(text, numbers="es") == expected

    assert normalize("un perro", numbers="es") == "un perro"
    assert normalize("una persona", numbers="es") == "una persona"
    assert normalize("millón millones", numbers="es") == "millón millones"
    assert normalize("un millones", numbers="es") == "un millones"
    # Leave regionally/contextually marked "un mil" forms untouched. The
    # RAE grammar notes this use in parts of America, especially financial or
    # legal documents; this normalizer does not choose a regional variant.
    assert normalize("un mil", numbers="es") == "un mil"
    assert normalize("un mil millones", numbers="es") == "un mil millones"
    # Repeated or increasing scales are malformed, so preserve the complete run.
    for malformed_scale in (
        "dos millones tres millones",
        "mil millón",
        "dos billones tres trillones",
    ):
        assert normalize(malformed_scale, numbers="es") == malformed_scale
    # Malformed/noncanonical sequences are preserved as a whole, not partly
    # rewritten into misleading values.
    for malformed in (
        "cien uno",
        "uno millones",
        "veintiuno millones",
        "treinta y uno millones",
        "ciento uno millones",
        "uno millón",
        "dos millón",
        "uno mil",
        "veintiuno mil",
        "treinta y uno mil",
        "ciento uno mil",
        "ciento cero",
        "ciento millones",
        "ciento mil",
        "cien y uno",
        "treinta y cero",
        "ciento treinta y cero",
        "cero mil",
        "mil cero",
        "dos mil cero",
        "mil y uno",
        "mil y cero",
        "dos millones y uno",
    ):
        assert normalize(malformed, numbers="es") == malformed
    assert normalize("primero", numbers="es") == "primero"
    assert normalize("doscientas", numbers="es") == "doscientas"
    # Spanish decimal commas must not be mistaken for thousands separators.
    assert normalize("1,234", numbers="es") == "1 234"
    assert normalize("1,234", numbers="en") == "1234"
    # Adjacent standalone Spanish numerals represent separate spoken values.
    assert normalize("treinta cuarenta", numbers="es") == "30 40"
    assert normalize("diez once", numbers="es") == "10 11"
    assert normalizer_version(numbers="es") == "1+numbers-es.1"

    reference = "Tengo treinta y dos años."
    hypothesis = "Tengo 32 años."
    assert normalize(reference, numbers="es") == normalize(hypothesis, numbers="es")
    assert wer(reference, hypothesis, numbers="es") == 0
    assert cer(reference, hypothesis, numbers="es") == 0


def test_german_cardinal_number_words_and_metrics():
    # German lexical forms and spellout rules follow CLDR's German RBNF data;
    # large-number spelling and long-scale values are checked against Duden.
    # https://github.com/unicode-org/cldr/blob/main/common/rbnf/de.xml
    # https://www.duden.de/sprachwissen/sprachratgeber/Schreibung-von-Zahlen
    examples = [
        ("null", "0"), ("eins", "1"), ("zwei", "2"), ("drei", "3"),
        ("vier", "4"), ("fünf", "5"), ("sechs", "6"), ("sieben", "7"),
        ("acht", "8"), ("neun", "9"), ("zehn", "10"), ("elf", "11"),
        ("zwölf", "12"), ("dreizehn", "13"), ("sechzehn", "16"),
        ("siebzehn", "17"), ("neunzehn", "19"), ("zwanzig", "20"),
        ("einundzwanzig", "21"), ("siebenundzwanzig", "27"),
        ("dreißig", "30"), ("vierzig", "40"), ("neunundneunzig", "99"),
        ("einhundert", "100"), ("hundert", "100"),
        ("einhunderteins", "101"), ("zweihundertfünfunddreißig", "235"),
        ("einhundertundfünf", "105"), ("hundertfünf", "105"),
        ("hundertfünfzig", "150"), ("neunhundertneunundneunzig", "999"),
        ("tausend", "1000"), ("eintausendeins", "1001"),
        ("tausendundeins", "1001"), ("eintausendundeins", "1001"),
        ("hunderttausend", "100000"), ("hunderttausendeins", "100001"),
        ("hundertzwanzigtausend", "120000"), ("hunderttausendfünf", "100005"),
        ("zweitausendzweihundertsechsundfünfzig", "2256"),
        ("neunhundertneunundneunzigtausendneunhundertneunundneunzig", "999999"),
        ("eine Million", "1000000"), ("zwei Millionen", "2000000"),
        ("eine Milliarde", "1000000000"), ("zwei Milliarden", "2000000000"),
        ("tausend Millionen", "1000000000"),
        ("eine Billion", "1000000000000"), ("eine Billiarde", "1000000000000000"),
        ("zwei Millionen dreihunderttausendvierhundertfünf", "2300405"),
        ("eins zwei drei", "123"), ("ZAHL: einundzwanzig", "zahl 21"),
    ]
    for text, expected in examples:
        assert normalize(text, numbers="de") == expected

    assert normalize("eine Katze", numbers="de") == "eine katze"
    assert normalize("ein Million", numbers="de") == "ein million"
    assert normalize("zwei Million", numbers="de") == "zwei million"
    assert normalize("eine Millionen", numbers="de") == "eine millionen"
    assert normalize("zwei Milliarden drei Millionen", numbers="de") == "2003000000"
    assert normalize("einhunderteine Million", numbers="de") == "101000000"
    assert normalize("einhunderteine Milliarden", numbers="de") == "101000000000"
    assert normalize("zwei Millionen dreizehn", numbers="de") == "2000013"
    assert normalize("zwei Millionen drei zehn", numbers="de") == "zwei millionen drei zehn"
    for malformed in ("zwei Millionen drei Millionen", "zwei Millionen drei Milliarden",
                      "zwei Milliarden drei Billionen",
                      "eins Millionen", "eins Million", "eins Milliarde",
                      "eins tausend", "tausend null", "zwei Millionen null",
                      "tausendnull", "eintausendnull", "zweitausendnull",
                      "eintausendund", "eine Million tausend Millionen",
                      "zwei Milliarden tausend Millionen"):
        assert normalize(malformed, numbers="de") == malformed.casefold()
    assert normalize("einundzwanzig vierzig", numbers="de") == "21 40"
    assert normalize("zwanzig drei vier", numbers="de") == "20 3 4"
    assert normalize("einundzwanzig vierzig neun", numbers="de") == "21 40 9"
    assert normalizer_version(numbers="de") == "1+numbers-de.1"
    assert normalize("1,5", numbers="de") == "1,5"
    assert normalize("3,14", numbers="de") == "3,14"
    assert normalize("1,234", numbers="de") == "1,234"
    # Keep the existing punctuation behavior for the other number modes.
    assert normalize("1,234", numbers="en") == "1234"
    assert normalize("1,234", numbers="tr") == "1234"
    assert normalize("1,234", numbers="es") == "1 234"
    assert normalize("einundzwanzig", numbers="de") == normalize("21", numbers="de")
    assert wer("einundzwanzig", "21", numbers="de") == 0
    assert cer("einundzwanzig", "21", numbers="de") == 0



def test_italian_cardinal_number_words_and_metrics():
    # CLDR supplies the spellout rules. Treccani, Crusca, and the University of
    # Messina verify Italian composition, spelling variants, and scale syntax.
    # https://raw.githubusercontent.com/unicode-org/cldr/main/common/rbnf/it.xml
    # https://raw.githubusercontent.com/unicode-org/cldr/main/common/main/it.xml
    # https://www.treccani.it/enciclopedia/numerali-prontuario_%28Enciclopedia-dell%27Italiano%29/
    # https://accademiadellacrusca.it/it/consulenza/quarantaquattro-gatti-in-fila-per-sei-col-resto-di-due-o-di-quando-e-come-scrivere-i-numeri-in-lettere/1077
    # https://dico.unime.it/ufaq/la-forma-dei-numerali-cardinali-e-ordinali/
    # https://dico.unime.it/ufaq/numeri-e-parole/
    # https://www.treccani.it/vocabolario/bilione/
    # https://www.treccani.it/enciclopedia/biliardo_%28Enciclopedia-della-Matematica%29/
    examples = [
        ("zero", "0"), ("uno", "1"), ("due", "2"), ("tre", "3"),
        ("quattro", "4"), ("cinque", "5"), ("sei", "6"),
        ("sette", "7"), ("otto", "8"), ("nove", "9"),
        ("dieci", "10"), ("undici", "11"), ("dodici", "12"),
        ("tredici", "13"), ("quattordici", "14"), ("quindici", "15"),
        ("sedici", "16"), ("diciassette", "17"), ("diciotto", "18"),
        ("diciannove", "19"), ("venti", "20"), ("ventuno", "21"),
        ("ventidue", "22"), ("ventitré", "23"), ("ventotto", "28"),
        ("trentuno", "31"), ("quarantatré", "43"),
        ("novantanove", "99"), ("cento", "100"),
        ("centotré", "103"), ("centouno", "101"), ("centuno", "101"), ("centootto", "108"),
        ("centotto", "108"), ("centottanta", "180"),
        ("centoottanta", "180"), ("duecentotré", "203"),
        ("duecentoventitré", "223"),
        ("novecentonovantanove", "999"), ("mille", "1000"),
        ("milleuno", "1001"), ("mille e uno", "1001"),
        ("cento e due", "102"), ("trecento e due", "302"),
        ("duemila e novantanove", "2099"),
        ("duemilatré", "2003"), ("duemilacentotré", "2103"),
        ("milleottocento", "1800"), ("duemila", "2000"),
        ("ventunomila", "21000"), ("ventunmila", "21000"),
        ("centoventitremilaquattrocentocinquantasei", "123456"),
        ("novecentonovantanovemilanovecentonovantanove", "999999"),
        ("un milione", "1000000"), ("due milioni", "2000000"),
        ("un milione e uno", "1000001"),
        ("un milione e novantunmila", "1091000"),
        ("due milioni e centomila", "2100000"),
        ("un miliardo", "1000000000"),
        ("due miliardi e tre", "2000000003"),
        ("due miliardi e tre milioni", "2003000000"),
        ("un bilione", "1000000000000"),
        ("due bilioni", "2000000000000"),
        ("un biliardo", "1000000000000000"),
        ("novecentonovantanove biliardi e novecentonovantanove bilioni e "
         "novecentonovantanove miliardi e novecentonovantanove milioni e "
         "novecentonovantanovemilanovecentonovantanove",
         "999999999999999999"),
        ("Ho ventitré libri.", "ho 23 libri"),
        ("VENTITRÉ", "23"),
    ]
    for text, expected in examples:
        assert normalize(text, numbers="it") == expected

    # Articles and bare scale nouns are not treated as numbers.
    assert normalize("un cane", numbers="it") == "un cane"
    assert normalize("milione", numbers="it") == "milione"
    assert normalize("un trilione", numbers="it") == "un trilione"
    # This opt-in lexical pass cannot distinguish quantities from ordinary or
    # figurative uses; document the visible false positives explicitly.
    assert normalize("grazie mille", numbers="it") == "grazie 1000"
    assert normalize("uno dei miei amici", numbers="it") == "1 dei miei amici"
    # Singular/plural agreement, conjunctions, and strictly descending scales.
    for malformed in (
        "uno milione", "due milione", "un milioni", "zero milioni",
        "ventiuno", "ventitre", "ventun", "duecentoottanta",
        "due mila", "zero mila", "mille e zero",
        "due milioni tre milioni", "due milioni e tre miliardi",
        "due miliardi e tre miliardi",
        "un milione due", "un milione e un", "un milione e due milioni tre",
    ):
        assert normalize(malformed, numbers="it") == malformed

    # Adjacent standalone numbers remain separate, including consecutive units.
    assert normalize("uno due", numbers="it") == "1 2"
    assert normalize("uno due tre", numbers="it") == "1 2 3"
    assert normalize("due tre", numbers="it") == "2 3"
    assert normalize("venti trenta", numbers="it") == "20 30"
    assert normalize("venti e uno", numbers="it") == "20 e 1"
    assert normalize("cento due", numbers="it") == "100 2"
    assert normalize("cento uno", numbers="it") == "100 1"
    # The shared punctuation contract splits hyphens; it must not invent 21.
    assert normalize("venti-uno", numbers="it") == "20 1"
    assert normalize("vent'uno", numbers="it") == "21"
    assert normalize("ventitre\u0301", numbers="it") == "23"
    assert normalize("  ventitré   libri ", numbers="it") == "23 libri"
    assert normalize("２３", numbers="it") == "23"
    # Italian decimal commas are retained; complete period groups are thousands.
    for decimal in ("1,5", "3,14", "1,234"):
        assert normalize(decimal, numbers="it") == decimal
    assert normalize("1.234", numbers="it") == "1234"
    assert normalize("12.345", numbers="it") == "12345"
    assert normalize("12.345.678", numbers="it") == "12345678"
    assert normalize("1.234,5", numbers="it") == "1234,5"
    assert normalize("12.34", numbers="it") == "12 34"
    assert normalize("1,234", numbers="en") == "1234"

    assert normalizer_version(numbers="it") == "1+numbers-it.2"
    assert normalizer_version() == "1"
    assert normalize("ventitré", numbers=False) == "ventitré"
    assert normalize("ventitré", numbers=True) == "ventitré"

    reference = "Ho ventitré anni."
    hypothesis = "Ho 23 anni."
    assert normalize(reference, numbers="it") == normalize(hypothesis, numbers="it")
    assert wer(reference, hypothesis, numbers="it") == 0
    assert cer(reference, hypothesis, numbers="it") == 0


def test_indonesian_cardinal_number_words_and_metrics():
    # Forms and ordering follow CLDR's Indonesian RBNF and the Indonesian
    # Reference Grammar; the current standard's scales and grouping were
    # checked against Tata Bahasa Baku Bahasa Indonesia.
    # https://github.com/unicode-org/cldr/blob/main/common/rbnf/id.xml
    # https://theswissbay.ch/pdf/Books/Linguistics/Mega%20linguistics%20pack/Austronesian/Indonesian%20Reference%20Grammar%20%28Sneddon%29.pdf
    # https://repositori.kemendikdasmen.go.id/16351/1/Tata%20Bahasa%20Baku%20Bahasa%20Ind.pdf
    # https://github.com/unicode-org/cldr/blob/main/common/main/id.xml
    examples = [
        ("nol", "0"),
        ("satu", "1"),
        ("dua", "2"),
        ("tiga", "3"),
        ("empat", "4"),
        ("lima", "5"),
        ("enam", "6"),
        ("tujuh", "7"),
        ("delapan", "8"),
        ("sembilan", "9"),
        ("sepuluh", "10"),
        ("sebelas", "11"),
        ("dua belas", "12"),
        ("sembilan belas", "19"),
        ("dua puluh", "20"),
        ("dua puluh satu", "21"),
        ("sembilan puluh sembilan", "99"),
        ("seratus", "100"),
        ("seratus satu", "101"),
        ("lima ratus lima puluh empat", "554"),
        ("sembilan ratus sembilan puluh sembilan", "999"),
        ("seribu", "1000"),
        ("seribu satu", "1001"),
        ("dua ribu tiga ratus", "2300"),
        ("tujuh ribu delapan ratus lima puluh sembilan", "7859"),
        ("sejuta", "1000000"),
        ("satu juta", "1000000"),
        ("dua juta lima ratus ribu", "2500000"),
        ("tiga juta empat ratus lima puluh enam ribu tujuh ratus delapan puluh sembilan",
         "3456789"),
        ("satu miliar", "1000000000"),
        ("dua miliar tiga juta", "2003000000"),
        ("satu triliun", "1000000000000"),
        ("sembilan ratus sembilan puluh sembilan triliun sembilan ratus sembilan puluh sembilan miliar sembilan ratus sembilan puluh sembilan juta sembilan ratus sembilan puluh sembilan ribu sembilan ratus sembilan puluh sembilan",
         "999999999999999"),
        ("TOTAL: dua puluh satu", "total 21"),
        ("DUA PULUH SATU", "21"),
    ]
    for text, expected in examples:
        assert normalize(text, numbers="id") == expected

    # Adjacent numbers are separate cardinals, not a digit string.
    assert normalize("satu dua", numbers="id") == "1 2"
    assert normalize("dua puluh tiga puluh", numbers="id") == "20 30"
    assert normalize("sebelas dua belas", numbers="id") == "11 12"
    assert normalize("dua ratus nol", numbers="id") == "200 0"
    assert normalize("antara dua dan tiga", numbers="id") == "antara 2 dan 3"
    assert normalize("seratus dan satu", numbers="id") == "100 dan 1"

    # Repeated/increasing scales and structurally malformed groups are kept
    # intact rather than partially rewritten.
    for malformed in (
        "dua juta tiga juta",
        "dua miliar tiga triliun",
        "seribu juta",
        "satu ribu",
        "satu ratus",
        "satu belas",
        "dua belas puluh",
        "dua ratus puluh",
        "dua juta nol",
        "nol ribu",
        "sejuta sejuta",
    ):
        assert normalize(malformed, numbers="id") == malformed

    # Words for digit-by-digit readings, fractions, ordinals, and indefinite
    # quantities are outside the cardinal parser.
    for unsupported in ("kosong", "setengah", "sepertiga", "kesepuluh", "belasan",
                        "tiga kosong dua", "satu setengah", "dua sepertiga",
                        "dua pertiga", "tiga perempat", "dua perlima", "dua perenam",
                        "dua perdelapan", "dua persepuluh", "dua perseratus",
                        "seperenam belas", "satu persen", "satu permil",
                        "dua koma lima", "dua titik lima", "dua biliun",
                        "dua kuadriliun"):
        assert normalize(unsupported, numbers="id") == unsupported
    # Punctuation is normalized by the shared base pipeline, but neither
    # number in the mixed-number fraction is converted.
    assert normalize("tiga dua-pertiga", numbers="id") == "tiga dua pertiga"
    assert normalize("Ini satu-satunya cara", numbers="id") == "ini satu satunya cara"
    assert normalize("tidak ada angka", numbers="id") == "tidak ada angka"
    assert normalize("jumlahnya sekitar dua puluh", numbers="id") == "jumlahnya sekitar 20"

    # CLDR specifies period grouping and comma decimals for Indonesian.
    assert normalize("1.234", numbers="id") == "1234"
    assert normalize("1.234.567", numbers="id") == "1234567"
    assert normalize("1,5", numbers="id") == "1,5"
    assert normalize("1.234,5", numbers="id") == "1234,5"
    assert normalize("1.234,5.", numbers="id") == "1234,5"
    assert normalize("1.234,5.678", numbers="id") == "1 234,5 678"
    assert normalize("12.34", numbers="id") == "12 34"
    assert normalize("12.345.67", numbers="id") == "12 345 67"
    assert normalize("1.234.567.89", numbers="id") == "1 234 567 89"
    assert normalize("1,234", numbers="id") == "1,234"
    assert normalize("dua-puluh-satu!", numbers="id") == "21"
    assert normalize("dua\u00a0puluh  satu", numbers="id") == "21"
    assert normalize("ＤＵＡ ＰＵＬＵＨ ＳＡＴＵ", numbers="id") == "21"
    assert normalize("١.٢٣٤", numbers="id") == "1234"

    # Indonesian grouping must consume the entire dotted digit sequence.
    # Italian retains its pre-existing prefix grouping behavior; this PR must
    # not silently alter that language's versioned normalization.
    assert normalize("12.345.67", numbers="it") == "12345 67"
    assert normalize("1.234.567.89", numbers="it") == "1234567 89"
    assert normalize("1.234,5", numbers="it") == "1234,5"

    assert normalizer_version(numbers="id") == "1+numbers-id.1"
    assert normalizer_version() == "1"
    assert normalize("dua puluh satu") == "dua puluh satu"
    assert normalize("dua puluh satu", numbers="en") == "dua puluh satu"
    assert normalize("satu juta", numbers="de") == "satu juta"
    assert normalize("einundzwanzig", numbers="id") == "einundzwanzig"

    # Fraction words are recognized compositionally: the per-/seper- prefix
    # is protected when followed by a supported single-word denominator.
    for fraction in ("dua seperdelapan", "tiga sepertujuh", "empat persepuluh",
                     "lima persembilan", "dua perseratus"):
        assert normalize(fraction, numbers="id") == fraction
    assert normalize("buku persembahan dua", numbers="id") == "buku persembahan 2"
    assert normalize("pernol", numbers="id") == "pernol"

    reference = "Saya berusia dua puluh satu tahun."
    hypothesis = "Saya berusia 21 tahun."
    assert normalize(reference, numbers="id") == normalize(hypothesis, numbers="id")
    assert wer(reference, hypothesis, numbers="id") == 0
    assert cer(reference, hypothesis, numbers="id") == 0


def test_brazilian_portuguese_cardinal_number_words_and_metrics():
    # CLDR supplies Portuguese cardinals, gender variants and scale names;
    # Brazilian references confirm local spelling, composition and separators.
    # https://raw.githubusercontent.com/unicode-org/cldr/main/common/rbnf/pt.xml
    # https://raw.githubusercontent.com/unicode-org/cldr/main/common/main/pt_BR.xml
    # https://cmbhweb.cmbh.mg.gov.br/atividade-legislativa/guia-de-reda%C3%A7%C3%A3o/algarismo-ou-extenso
    # https://funag.gov.br/manual/index.php?title=N%C3%BAmeros
    # https://www.academia.org.br/nossa-lingua/formulario-ortografico
    # https://michaelis.uol.com.br/palavra/e3Qd8/quatrilh%C3%A3o/
    # https://www.aulete.com.br/quatrilh%C3%A3o
    # https://aclanthology.org/2021.stil-1.37.pdf
    examples = [
        ("zero", "0"),
        ("um", "1"),
        ("uma", "1"),
        ("duas", "2"),
        ("três", "3"),
        ("quatorze", "14"),
        ("catorze", "14"),
        ("dezesseis", "16"),
        ("dezessete", "17"),
        ("vinte e um", "21"),
        ("vinte e três", "23"),
        ("noventa e nove", "99"),
        ("cem", "100"),
        ("cento e um", "101"),
        ("duzentos", "200"),
        ("duzentas e uma", "201"),
        ("quinhentos e sessenta e seis", "566"),
        ("novecentos e noventa e nove", "999"),
        ("mil", "1000"),
        ("mil e um", "1001"),
        ("mil e duzentos", "1200"),
        ("dois mil e vinte e seis", "2026"),
        ("duas mil e uma", "2001"),
        ("duzentas mil", "200000"),
        ("um milhão", "1000000"),
        ("dois milhões e trezentos mil e quatro", "2300004"),
        ("um bilhão e dois milhões e três mil e quatro", "1002003004"),
        ("três trilhões", "3000000000000"),
        ("quatro quadrilhões", "4000000000000000"),
        ("um quatrilhão", "1000000000000000"),
        ("dois quatrilhões", "2000000000000000"),
        ("dois quatrilhões e trezentos bilhões", "2000300000000000"),
        (
            "novecentos e noventa e nove quadrilhões, "
            "novecentos e noventa e nove trilhões, "
            "novecentos e noventa e nove bilhões, "
            "novecentos e noventa e nove milhões, "
            "novecentos e noventa e nove mil, novecentos e noventa e nove",
            "999999999999999999",
        ),
    ]
    for text, expected in examples:
        assert normalize(text, numbers="pt-BR") == expected

    # Adjacent standalone values remain separate, with e retained as a
    # conjunction. The longest valid cardinal prefix consumes its own e.
    assert normalize("vinte trinta", numbers="pt-BR") == "20 30"
    assert normalize("dois e três", numbers="pt-BR") == "2 e 3"
    assert normalize("cem dois", numbers="pt-BR") == "100 2"
    assert normalize("vinte e trinta", numbers="pt-BR") == "20 e 30"
    for spoken, numeric in (
        ("vinte e três e quatro", "23 e 4"),
        ("cento e vinte e três e quatro", "123 e 4"),
        ("dois e três e quatro", "2 e 3 e 4"),
    ):
        assert normalize(spoken, numbers="pt-BR") == normalize(numeric, numbers="pt-BR")

    # Equal/increasing scales, bad gender/plural agreement and malformed
    # compounds are preserved as complete phrases.
    for malformed in (
        "dois milhões três milhões",
        "dois milhões e três milhões",
        "dois bilhões e três trilhões",
        "mil milhão",
        "um mil",
        "dois milhão",
        "um milhões",
        "um quatrilhões",
        "dois quatrilhão",
        "duzentas milhões",
        "cento milhão",
        "dois milhões e zero",
        "duzentos e cem",
        "cento e vinte e cem",
        "duzentos vinte",
        "cento e",
        "zero mil",
        "zero mil e cinco",
    ):
        assert normalize(malformed, numbers="pt-BR") == malformed

    # Fractions and ordinals are out of scope and should not leave a converted
    # numerator behind; these fractional examples are in Brazilian references.
    for unsupported in (
        "dois terços",
        "três quartos",
        "três quintos",
        "três décimos",
        "dois centésimos",
        "dois quinze avos",
        "três meios",
        "dois meios",
        "um quarto",
        "dois e meio",
        "primeiro",
        "um segundo",
        "a quarta tentativa",
        "não havia número",
    ):
        assert normalize(unsupported, numbers="pt-BR") == unsupported
    # Context-free cardinals in ordinary prose can be false positives.
    assert normalize("tenho um livro", numbers="pt-BR") == "tenho 1 livro"

    # The shared pipeline handles accents, casefolding, NFKC, whitespace and
    # punctuation; hyphens are punctuation, not a separate spelling rule.
    assert normalize("  TRÊS\u00a0MIL  ", numbers="pt-BR") == "3000"
    assert normalize("vinte-e-um", numbers="pt-BR") == "21"
    assert normalize("duzentas e uma!", numbers="pt-BR") == "201"
    assert normalize("２３", numbers="pt-BR") == "23"

    # Brazilian Portuguese decimal commas are retained. Only complete, valid
    # period-group sequences are removed; malformed groups are never partially
    # joined, including malformed decimal/group mixtures.
    assert normalize("1,234", numbers="pt-BR") == "1,234"
    assert normalize("1,5", numbers="pt-BR") == "1,5"
    assert normalize("1.234", numbers="pt-BR") == "1234"
    assert normalize("12.345.678", numbers="pt-BR") == "12345678"
    assert normalize("1.234,5", numbers="pt-BR") == "1234,5"
    assert normalize("1.234,5.", numbers="pt-BR") == "1234,5"
    assert normalize("12.34", numbers="pt-BR") == "12 34"
    assert normalize("12.345.67", numbers="pt-BR") == "12 345 67"
    assert normalize("1.234,5.678", numbers="pt-BR") == "1 234,5 678"
    assert normalize("١.٢٣٤", numbers="pt-BR") == "1234"

    assert normalizer_version(numbers="pt-BR") == "1+numbers-pt-BR.1"
    assert normalizer_version() == "1"
    assert normalize("vinte e três") == "vinte e três"
    assert normalize("vinte e três", numbers="en") == "vinte e três"
    # This opt-in path must not change punctuation semantics in other modes.
    assert normalize("1,234", numbers="it") == "1,234"
    assert normalize("1.234,5.678", numbers="id") == "1 234,5 678"

    reference = "A resposta foi vinte e três."
    hypothesis = "A resposta foi 23."
    assert normalize(reference, numbers="pt-BR") == normalize(hypothesis, numbers="pt-BR")
    assert wer(reference, hypothesis, numbers="pt-BR") == 0
    assert cer(reference, hypothesis, numbers="pt-BR") == 0


def test_hindi_cardinal_number_words_and_metrics():
    # Cardinal spellings follow Unicode CLDR's Hindi RBNF. Explicit spellings
    # attested by BIS or the Hindi cardinal grammar are accepted as variants.
    # https://raw.githubusercontent.com/unicode-org/cldr/main/common/rbnf/hi.xml
    # https://www.bis.gov.in/wp-content/uploads/2025/03/ISH16500_2012.pdf
    # https://tplsites.s3.amazonaws.com/resources/HINin-ENGus/grammar/Cardinal_Numerals.htm
    # https://tplsites.s3.amazonaws.com/resources/HINin-ENGus/grammar/Ordinal_Numerals.htm
    # https://tplsites.s3.amazonaws.com/resources/HINin-ENGus/grammar/Fractional_Numerals.htm
    # https://chti.rajbhasha.gov.in/pdf/Prabodh_Paathmaala.pdf
    lexical_examples = [
        ("शून्य", "0"), ("एक", "1"), ("दो", "2"), ("तीन", "3"),
        ("चार", "4"), ("पाँच", "5"), ("पांच", "5"),
        ("छह", "6"), ("छै", "6"),
        ("सात", "7"),
        ("आठ", "8"), ("नौ", "9"), ("दस", "10"), ("ग्यारह", "11"),
        ("बारह", "12"), ("तेरह", "13"), ("चौदह", "14"),
        ("पन्द्रह", "15"), ("पंद्रह", "15"), ("सोलह", "16"),
        ("सत्रह", "17"), ("अठारह", "18"), ("उन्नीस", "19"),
        ("बीस", "20"), ("इक्कीस", "21"), ("बाईस", "22"),
        ("तेईस", "23"), ("चौबीस", "24"), ("पच्चीस", "25"),
        ("छब्बीस", "26"), ("सत्ताईस", "27"), ("अट्ठाईस", "28"),
        ("उनतीस", "29"), ("तीस", "30"), ("चालीस", "40"),
        ("पचास", "50"), ("साठ", "60"), ("सत्तर", "70"),
        ("तिरेपन", "53"),
        ("सरसठ", "67"),
        ("अस्सी", "80"), ("नब्बे", "90"), ("उनासी", "79"),
        ("उन्यासी", "79"), ("अठासी", "88"),
        ("इक्यानबे", "91"), ("इक्यानवे", "91"),
        ("बानबे", "92"), ("बानवे", "92"),
        ("तिरानबे", "93"), ("तिरानवे", "93"),
        ("चौरानबे", "94"), ("चौरानवे", "94"),
        ("पंचानबे", "95"), ("पचानवे", "95"),
        ("छियानबे", "96"), ("छियानवे", "96"),
        ("सत्तानबे", "97"), ("अट्ठानबे", "98"), ("अठानवे", "98"),
        ("निन्यानबे", "99"),
        # Attested spellings that differ from CLDR.
        ("ब्यालीस", "42"), ("चवालीस", "44"), ("तिरसठ", "63"),
    ]
    for text, expected in lexical_examples:
        assert normalize(text, numbers="hi") == expected

    compounds = [
        ("सौ", "100"), ("एक सौ", "100"), ("तीन सौ पचास", "350"),
        ("चार सौ पाँच", "405"), ("नौ सौ निन्यानबे", "999"),
        ("उन्नीस सौ अट्ठाईस", "1928"), ("ब्यालीस सौ बारह", "4212"),
        ("हज़ार", "1000"), ("एक हजार एक", "1001"),
        ("एक हज़ार एक", "1001"),
        ("एक सौ हज़ार", "100000"), ("एक लाख", "100000"),
        ("पचास लाख", "5000000"), ("एक करोड़", "10000000"),
        ("एक करोड़", "10000000"),
        ("दो करोड़", "20000000"),
        ("एक अरब", "1000000000"), ("पाँच खरब", "500000000000"),
        ("नौ लाख छत्तीस हज़ार एक सौ सैंतालीस", "936147"),
        ("दो करोड़ तीन लाख चार हज़ार पाँच सौ छह", "20304506"),
        ("निन्यानबे खरब निन्यानबे अरब निन्यानबे करोड़ निन्यानबे लाख "
         "निन्यानबे हज़ार नौ सौ निन्यानबे", "9999999999999"),
        ("एक सौ पच्चीस हज़ार", "125000"),
        ("तीस चालीस", "30 40"),
        ("एक दो तीन", "1 2 3"),
        ("छः", "6"),
        ("  तेईस\u00a0हज़ार  ", "23000"),
        ("तीन-सौ-पाँच", "305"),
        ("तेईस!", "23"),
    ]
    for text, expected in compounds:
        assert normalize(text, numbers="hi") == expected

    for malformed in (
        "शून्य सौ", "शून्य हज़ार", "शून्य लाख पाँच", "एक सौ शून्य",
        "एक लाख एक करोड़", "एक करोड़ एक करोड़", "एक खरब एक खरब",
        "एक लाख एक सौ हज़ार", "एक सौ सौ", "एक नील", "दो पद्म",
        "एक करोड़ शून्य", "एक लाख तेईस खरब",
    ):
        assert normalize(malformed, numbers="hi") == malformed

    # Protect out-of-scope fractions, ordinals, collectives, and decimals from
    # partial numerator conversion.
    for unsupported in (
        "तीन चौथाई", "एक तिहाई", "तीन बटा पाँच", "चार बटे नौ", "एक पाव",
        "आधा दो", "एक आध दिन", "आधी किताब", "आधे घंटे", "सवा तीन", "डेढ़",
        "ढाई", "पौने चार", "पहला", "दूसरी", "एक पहला", "दो दूसरी",
        "तीन चौथे", "चार पाँचवीं", "एक सौवाँ", "एक सौवीं",
        "एक सातवाँ", "दो तेईसवीं",
        "दोनों", "हज़ारों", "करोड़ों", "एक सैकड़ा", "एक दर्जन",
        "एक दशमलव पाँच", "ऋण तीन", "तीन और पाँच", "तीन सौ और पाँच",
        "तीन प्रतिशत",
    ):
        assert normalize(unsupported, numbers="hi") == unsupported

    assert normalizer_version(numbers="hi") == "1+numbers-hi.2"
    assert normalize("तेईस", numbers=False) == "तेईस"
    assert normalize("तेईस") == "तेईस"
    assert normalize("एक किताब", numbers="hi") == "1 किताब"  # context-free limitation

    reference = "मेरी उम्र तेईस साल है।"
    hypothesis = "मेरी उम्र 23 साल है।"
    assert normalize(reference, numbers="hi") == normalize(hypothesis, numbers="hi")
    assert wer(reference, hypothesis, numbers="hi") == 0
    assert cer(reference, hypothesis, numbers="hi") == 0


def test_hindi_numeric_grouping_is_locale_aware_and_complete():
    # CLDR hi number format is #,##,##0.###: Indian comma grouping and a
    # decimal point. Do not partially strip malformed Western groupings.
    # https://raw.githubusercontent.com/unicode-org/cldr/main/common/main/hi.xml
    assert normalize("1,234", numbers="hi") == "1234"
    assert normalize("12,345", numbers="hi") == "12345"
    assert normalize("1,23,456", numbers="hi") == "123456"
    assert normalize("12,34,567.89", numbers="hi") == "1234567.89"
    assert normalize("1,234.", numbers="hi") == "1234"
    assert normalize("1,23,456.", numbers="hi") == "123456"
    assert normalize("1,23,456.78.", numbers="hi") == "123456.78"
    assert normalize("1,234,", numbers="hi") == "1234"
    assert normalize("1,23,456,", numbers="hi") == "123456"
    assert normalize("1,23,456.78,", numbers="hi") == "123456.78"
    assert normalize("१२,३४,५६७.८९", numbers="hi") == "1234567.89"
    assert normalize("1.234", numbers="hi") == "1.234"
    assert normalize("1,234,567", numbers="hi") == "1 234 567"
    assert normalize("1,234,567.", numbers="hi") == "1 234 567"
    assert normalize("1,234,567,", numbers="hi") == "1 234 567"
    assert normalize("12,34,56,789", numbers="hi") == "123456789"
    assert normalize("1,23,45,678", numbers="hi") == "12345678"
    decomposed_crore = "एक करोड\u093c"
    assert unicodedata.normalize("NFKC", decomposed_crore) == "एक करोड़"
    assert normalize(decomposed_crore, numbers="hi") == "10000000"
    assert normalize("1,234,56", numbers="hi") == "1 234 56"
    # Every existing mode keeps its own opt-in behavior and version.
    assert normalize("1,234", numbers="en") == "1234"
    assert normalize("1,234", numbers="es") == "1 234"
    assert normalizer_version(numbers="pt-BR") == "1+numbers-pt-BR.1"


def test_turkish_number_words_and_metrics():
    # TDK documents ordinal spelling and digit-suffix conventions; lexical test
    # examples are author-written and cross-checked against Turkish references.
    # https://tdk.gov.tr/icerik/yazim-kurallari/sayilarin-yazilisi/
    # No external corpus or number-word list is bundled or used at runtime.
    examples = [
        ("sıfır", "0"),
        ("yirmi bir", "21"),
        ("kırk iki", "42"),
        ("yüz yirmi üç", "123"),
        ("dokuz yüz doksan dokuz", "999"),
        ("iki bin yirmi altı", "2026"),
        ("İKİ BİN YİRMİ ALTI", "2026"),
        ("KIRK İKİ", "42"),
        ("ALTMIŞ", "60"),
        ("bir milyon iki yüz otuz dört bin beş yüz altmış yedi", "1234567"),
        ("bir iki üç", "123"),  # Unit words spoken digit by digit.
        ("Toplam kırk iki puan aldım.", "toplam 42 puan aldım"),
        ("İki yüz otuz dört kişi geldi.", "234 kişi geldi"),
    ]
    for text, expected in examples:
        assert normalize(text, numbers="tr") == expected
    assert normalize("Toplam ٤٢ puan", numbers="tr") == "toplam 42 puan"

    reference = "Bu sınavdan kırk iki puan aldım."
    hypothesis = "Bu sınavdan 42 puan aldım."
    assert normalize(reference, numbers="tr") == normalize(hypothesis, numbers="tr")
    assert wer(reference, hypothesis, numbers="tr") == 0
    assert cer(reference, hypothesis, numbers="tr") == 0


def test_turkish_ordinal_words_and_metrics():
    # Ordinal lexical forms are hand-authored; TDK supports the writing
    # conventions; Zemberek (Apache-2.0) lists sıfırıncı and katrilyonuncu,
    # while Omniglot lists katrilyoncu as an attested variant:
    # https://github.com/ahmetaa/zemberek-nlp/blob/master/morphology/src/main/resources/tr/turkish-ordinal-numbers.txt
    # https://omniglot.com/language/numbers/turkish.htm
    examples = [
        ("sıfırıncı", "0"),
        ("birinci", "1"),
        ("İKİNCİ", "2"),
        ("üçüncü", "3"),
        ("dördüncü", "4"),
        ("beşinci", "5"),
        ("altıncı", "6"),
        ("yedinci", "7"),
        ("sekizinci", "8"),
        ("dokuzuncu", "9"),
        ("onuncu", "10"),
        ("yirminci", "20"),
        ("kırkıncı", "40"),
        ("doksanıncı", "90"),
        ("yüzüncü", "100"),
        ("bininci", "1000"),
        ("milyonuncu", "1000000"),
        ("milyarıncı", "1000000000"),
        ("trilyonuncu", "1000000000000"),
        ("katrilyoncu", "1000000000000000"),
        ("katrilyonuncu", "1000000000000000"),
        ("yirmi birinci", "21"),
        ("yüz yirmi üçüncü", "123"),
        ("iki bin yirmi altıncı", "2026"),
        ("iki milyonuncu", "2000000"),
        ("Bu, yarışın üçüncü turu.", "bu yarışın 3 turu"),
        ("Birinci, ikinci ve üçüncü oldular.", "1 2 ve 3 oldular"),
    ]
    for text, expected in examples:
        assert normalize(text, numbers="tr") == expected

    reference = "Bugün yarışın yirmi birinci günü."
    hypothesis = "Bugün yarışın 21'inci günü."
    assert normalize(reference, numbers="tr") == normalize(hypothesis, numbers="tr")
    assert wer(reference, hypothesis, numbers="tr") == 0
    assert cer(reference, hypothesis, numbers="tr") == 0


@pytest.mark.parametrize("text, expected", [
    ("0'ıncı", "0"),
    ("1'inci", "1"),
    ("2'nci", "2"),
    ("3'üncü", "3"),
    ("4'üncü", "4"),
    ("15’inci", "15"),
    ("56’ncı", "56"),
    ("56'ncı sırada", "56 sırada"),
    ("1'inci/2'nci", "1 2"),
])
def test_turkish_digit_ordinal_suffixes(text, expected):
    assert normalize(text, numbers="tr") == expected


def test_turkish_version_and_english_alias():
    assert normalizer_version(numbers="tr") == "1+numbers-tr.2"
    assert normalizer_version(numbers="en") == normalizer_version(numbers=True) == "1+numbers-en.1"
    assert normalize("twenty one", numbers="en") == normalize("twenty one", numbers=True) == "21"
    assert normalize("birinci", numbers=True) == "birinci"


@pytest.mark.parametrize("numbers", ["FR", "TR", ""])
def test_unsupported_number_language_is_rejected(numbers):
    with pytest.raises(ValueError, match="unsupported number-normalization language"):
        normalize("hello", numbers=numbers)
    with pytest.raises(ValueError, match="unsupported number-normalization language"):
        normalizer_version(numbers=numbers)


def test_non_boolean_non_string_number_option_is_rejected():
    with pytest.raises(TypeError, match="numbers must be"):
        normalize("hello", numbers=1)


@pytest.mark.parametrize("text, expected", [
    ("four seven two nine", "4729"),                      # digit by digit
    ("one two", "12"),
    ("seven", "7"),
    ("fifteen", "15"),
    ("twenty one", "21"),
    ("twenty-one", "21"),
    ("one hundred twenty", "120"),
    ("one hundred and twenty", "120"),
    ("twelve hundred", "1200"),
    ("one thousand two hundred", "1200"),
    ("two million three hundred thousand", "2300000"),
    ("hundred", "100"),
    ("three fifteen", "3 15"),                            # a word that cannot continue starts a new number
    ("twenty twenty", "20 20"),
    ("one thousand one thousand", "1000 1000"),
    ("one hundred one hundred", "100 100"),
    ("one thousand one", "1001"),
    ("one hundred one", "101"),
    ("nineteen eighty", "19 80"),                         # years in pairs: not covered
    ("rock and roll", "rock and roll"),                   # "and" only joins number words
    ("one hundred and some", "100 and some"),
    ("the one I like", "the 1 i like"),
])
def test_english_number_words(text, expected):
    assert normalize(text, numbers=True) == expected


def test_run_stt_applies_turkish_to_both_texts_and_records_version(tmp_path):
    with wave.open(str(tmp_path / "a.wav"), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(16000)
        w.writeframes(b"\x00\x00" * 16000)
    m = tmp_path / "m.csv"
    m.write_text("id,path,reference,language,license,source\n"
                 "a,a.wav,Bu sınavdan kırk iki puan aldım.,tr,MIT,author-written MIT test\n", encoding="utf-8")
    items, problems = load_manifest(m)
    assert problems == []

    rows = run_stt(lambda path, language: "Bu sınavdan 42 puan aldım.", items, numbers="tr")
    assert summarize(rows)["tr"]["wer"] == 0
    assert summarize(rows)["tr"]["cer"] == 0
    _, json_path = write_results(tmp_path / "out", "fake", rows, environment_info())
    saved = json.loads(pathlib.Path(json_path).read_text(encoding="utf-8"))
    assert saved["meta"]["normalizer_version"] == "1+numbers-tr.2"


def test_run_stt_applies_italian_and_records_version(tmp_path):
    with wave.open(str(tmp_path / "a.wav"), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(16000)
        w.writeframes(b"\x00\x00" * 16000)
    m = tmp_path / "m.csv"
    m.write_text("id,path,reference,language,license,source\n"
                 "a,a.wav,Ho ventitré anni.,it,MIT,author-written MIT test\n", encoding="utf-8")
    items, problems = load_manifest(m)
    assert problems == []

    rows = run_stt(lambda path, language: "Ho 23 anni.", items, numbers="it")
    assert summarize(rows)["it"]["wer"] == 0
    assert summarize(rows)["it"]["cer"] == 0
    _, json_path = write_results(tmp_path / "out", "fake", rows, environment_info())
    saved = json.loads(pathlib.Path(json_path).read_text(encoding="utf-8"))
    assert saved["meta"]["normalizer_version"] == "1+numbers-it.2"


def test_run_stt_applies_indonesian_and_records_version(tmp_path):
    with wave.open(str(tmp_path / "a.wav"), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(16000)
        w.writeframes(b"\x00\x00" * 16000)
    m = tmp_path / "m.csv"
    m.write_text("id,path,reference,language,license,source\n"
                 "a,a.wav,Saya berusia dua puluh satu tahun.,id,MIT,author-written MIT test\n",
                 encoding="utf-8")
    items, problems = load_manifest(m)
    assert problems == []

    rows = run_stt(lambda path, language: "Saya berusia 21 tahun.", items, numbers="id")
    assert summarize(rows)["id"]["wer"] == 0
    assert summarize(rows)["id"]["cer"] == 0
    _, json_path = write_results(tmp_path / "out", "fake", rows, environment_info())
    saved = json.loads(pathlib.Path(json_path).read_text(encoding="utf-8"))
    assert saved["meta"]["normalizer_version"] == "1+numbers-id.1"


def test_run_stt_applies_brazilian_portuguese_and_records_version(tmp_path):
    with wave.open(str(tmp_path / "a.wav"), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(16000)
        w.writeframes(b"\x00\x00" * 16000)
    manifest = tmp_path / "m.csv"
    manifest.write_text(
        "id,path,reference,language,license,source\n"
        "a,a.wav,A resposta foi vinte e três.,pt-BR,MIT,author-written MIT test\n",
        encoding="utf-8",
    )
    items, problems = load_manifest(manifest)
    assert problems == []

    rows = run_stt(lambda path, language: "A resposta foi 23.", items, numbers="pt-BR")
    assert summarize(rows)["pt-BR"]["wer"] == 0
    assert summarize(rows)["pt-BR"]["cer"] == 0
    _, json_path = write_results(tmp_path / "out", "fake", rows, environment_info())
    saved = json.loads(pathlib.Path(json_path).read_text(encoding="utf-8"))
    assert saved["meta"]["normalizer_version"] == "1+numbers-pt-BR.1"


def test_run_stt_applies_hindi_and_records_version(tmp_path):
    with wave.open(str(tmp_path / "a.wav"), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(16000)
        w.writeframes(b"\x00\x00" * 16000)
    manifest = tmp_path / "m.csv"
    manifest.write_text(
        "id,path,reference,language,license,source\n"
        "a,a.wav,मेरी उम्र तेईस साल है।,hi,MIT,author-written MIT test\n",
        encoding="utf-8",
    )
    items, problems = load_manifest(manifest)
    assert problems == []

    rows = run_stt(lambda path, language: "मेरी उम्र 23 साल है।", items, numbers="hi")
    assert summarize(rows)["hi"]["wer"] == 0
    assert summarize(rows)["hi"]["cer"] == 0
    _, json_path = write_results(tmp_path / "out", "fake", rows, environment_info())
    saved = json.loads(pathlib.Path(json_path).read_text(encoding="utf-8"))
    assert saved["meta"]["normalizer_version"] == "1+numbers-hi.2"


def test_run_stt_does_not_infer_number_normalizer_from_manifest_language(tmp_path):
    with wave.open(str(tmp_path / "a.wav"), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(16000)
        w.writeframes(b"\x00\x00" * 16000)
    m = tmp_path / "m.csv"
    m.write_text("id,path,reference,language,license,source\n"
                 "a,a.wav,Bu sınavdan kırk iki puan aldım.,tr,MIT,author-written MIT test\n", encoding="utf-8")
    items, problems = load_manifest(m)
    assert problems == []

    rows = run_stt(lambda path, language: "Bu sınavdan 42 puan aldım.", items)
    assert summarize(rows)["tr"]["wer"] == pytest.approx(2 / 6)
    assert summarize(rows)["tr"]["cer"] > 0
    _, json_path = write_results(tmp_path / "out", "fake", rows, environment_info())
    saved = json.loads(pathlib.Path(json_path).read_text(encoding="utf-8"))
    assert saved["meta"]["normalizer_version"] == "1"


@pytest.mark.parametrize("text, expected", [
    ("1,200", "1200"),
    ("12,345,678", "12345678"),
    ("3:15", "3 15"),
    ("$120", "120"),
    ("1,2", "1 2"),                                       # not a thousands separator
    ("४७२९", "4729"),                 # Devanagari digits
    ("௪௭", "47"),                               # Tamil digits
])
def test_digits(text, expected):
    assert normalize(text, numbers=True) == expected


def test_indic_text_is_untouched():
    hi = "नमस्ते दुनिया"
    assert normalize(hi, numbers=True) == normalize(hi)


def test_run_stt_passes_the_option(tmp_path):
    with wave.open(str(tmp_path / "a.wav"), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(16000)
        w.writeframes(b"\x00\x00" * 16000)
    m = tmp_path / "m.csv"
    m.write_text("id,path,reference,language,license,source\n"
                 "a,a.wav,order number four seven two nine,en,CC-BY-4.0,test\n", encoding="utf-8")
    items, problems = load_manifest(m)
    assert problems == []

    def engine(path, lang):
        return "order number 4729"

    assert summarize(run_stt(engine, items))["en"]["wer"] == pytest.approx(4 / 6)
    rows = run_stt(engine, items, numbers=True)
    assert summarize(rows)["en"]["wer"] == 0
    _, json_path = write_results(tmp_path / "out", "fake", rows, environment_info())
    saved = json.loads(pathlib.Path(json_path).read_text(encoding="utf-8"))
    assert saved["meta"]["normalizer_version"] == "1+numbers-en.1"


def test_malay_cardinals_follow_cldr_and_dbp_values():
    cases = {
        "kosong": "0",
        "sifar": "0",
        "satu": "1",
        "sepuluh": "10",
        "sebelas": "11",
        "dua belas": "12",
        "sembilan belas": "19",
        "dua puluh": "20",
        "dua puluh satu": "21",
        "sembilan puluh sembilan": "99",
        "seratus": "100",
        "seratus satu": "101",
        "satu ratus satu": "101",
        "dua ratus sepuluh": "210",
        "sembilan ratus sembilan puluh sembilan": "999",
        "seribu": "1000",
        "seribu satu": "1001",
        "satu ribu satu ratus": "1100",
        "sembilan ratus sembilan puluh sembilan ribu sembilan ratus sembilan puluh sembilan": "999999",
        "sejuta": "1000000",
        "satu juta dua ratus ribu": "1200000",
        "satu bilion": "1000000000",
        "dua bilion tiga juta empat ribu lima": "2003004005",
        "satu trilion": "1000000000000",
        "empat trilion lima bilion enam juta tujuh ribu lapan": "4005006007008",
        "satu kuadrilion": "1000000000000000",
        "sembilan ratus sembilan puluh sembilan kuadrilion sembilan ratus sembilan puluh sembilan trilion sembilan ratus sembilan puluh sembilan bilion sembilan ratus sembilan puluh sembilan juta sembilan ratus sembilan puluh sembilan ribu sembilan ratus sembilan puluh sembilan": "999999999999999999",
    }
    for words, expected in cases.items():
        assert normalize(words, numbers="ms") == expected


def test_malay_malformed_scales_and_ambiguous_compounds_are_preserved():
    malformed = (
        "dua juta tiga juta",
        "dua ribu satu juta",
        "satu bilion dua trilion",
        "dua ratus tiga ratus",
        "dua puluh puluh tiga",
        "dua juta juta",
        "kosong ribu",
        "sifar juta lima",
        "kosong juta lima",
        "satu kuintilion",
    )
    for phrase in malformed:
        assert normalize(phrase, numbers="ms") == phrase

    # Simple adjacent number words are separate readings. A marker-bearing
    # ambiguous or malformed phrase is kept whole instead of split by guess.
    assert normalize("dua tiga", numbers="ms") == "2 3"
    assert normalize("sepuluh sebelas", numbers="ms") == "10 11"
    assert normalize("dua puluh tiga puluh empat", numbers="ms") == (
        "dua puluh tiga puluh empat"
    )


def test_malay_excluded_constructions_are_not_partially_normalized():
    for phrase in (
        "dua per tiga",
        "dua pertiga",
        "tiga perempat",
        "satu perdua",
        "tiga suku",
        "dua perpuluhan lima",
        "negatif dua",
        "negatif dua puluh satu",
        "satu juta negatif dua",
        "satu pertama",
        "satu ke tiga",
        "dua puluh tiga mei",
        "dua puluh ringgit",
    ):
        assert normalize(phrase, numbers="ms") == phrase
    assert normalize("satu-satunya cara", numbers="ms") == "satu satunya cara"
    assert normalize("tidak ada nombor", numbers="ms") == "tidak ada nombor"


def test_malay_unicode_whitespace_hyphens_and_punctuation():
    assert normalize("  DUA\u00a0PULUH  SATU! ", numbers="ms") == "21"
    assert normalize("dua-puluh-satu!", numbers="ms") == "21"
    assert normalize("２３", numbers="ms") == "23"
    assert normalize("١,٢٣٤", numbers="ms") == "1234"


def test_malay_grouping_and_decimal_punctuation_are_conservative():
    cases = {
        "1,234": "1234",
        "12,345,678": "12345678",
        "1,234,": "1234",
        "1,234,567,": "1234567",
        "1,234.": "1234",
        "1.234": "1.234",
        "1.234.": "1.234",
        "1,234.56": "1234.56",
        "1,234.56,": "1234.56",
        "1,234.56,.": "1 234.56",
        "1,234.5.": "1234.5",
        "12,34": "12 34",
        "1,23,456": "1 23 456",
        "1,23,456,": "1 23 456",
        "1,234,56": "1 234 56",
        "1,234.5,678": "1 234.5 678",
    }
    for text, expected in cases.items():
        assert normalize(text, numbers="ms") == expected


def test_malay_numbers_are_opt_in_versioned_and_wer_cer_equivalent():
    words = "dua puluh satu"
    numeric = "21"
    assert normalize(words) == words
    assert normalize(words, numbers=False) == words
    assert normalize(words, numbers=True) == words
    assert normalizer_version(numbers="ms") == "1+numbers-ms.1"
    assert normalizer_version() == "1"
    assert normalizer_version(numbers="en") == "1+numbers-en.1"
    assert normalizer_version(numbers="tr") == "1+numbers-tr.2"
    assert normalizer_version(numbers="es") == "1+numbers-es.1"
    assert normalizer_version(numbers="de") == "1+numbers-de.1"
    assert normalizer_version(numbers="it") == "1+numbers-it.2"
    assert normalizer_version(numbers="id") == "1+numbers-id.1"
    assert normalizer_version(numbers="pt-BR") == "1+numbers-pt-BR.1"
    assert normalizer_version(numbers="hi") == "1+numbers-hi.2"
    assert normalize(words, numbers="ms") == normalize(numeric, numbers="ms")
    assert wer(words, numeric, numbers="ms") == 0
    assert cer(words, numeric, numbers="ms") == 0

    # Opting into Malay must leave the already published modes isolated.
    assert normalize("twenty one", numbers="en") == "21"
    assert normalize("kırk iki", numbers="tr") == "42"
    assert normalize("treinta y dos", numbers="es") == "32"
    assert normalize("einundzwanzig", numbers="de") == "21"
    assert normalize("ventitré", numbers="it") == "23"
    assert normalize("dua puluh satu", numbers="id") == "21"
    assert normalize("vinte e três", numbers="pt-BR") == "23"
    assert normalize("तेईस", numbers="hi") == "23"


# Chinese (Mandarin) cardinals. Sources checked for the word tables and the
# composition rules: Unicode CLDR Mandarin number system data
# (https://github.com/unicode-org/cldr/blob/main/common/rbnf/zh.xml), CLDR's
# number-formatting specification
# (https://unicode.org/reports/tr35/tr35-numbers.html), and Chinese numeral
# rules (https://zh.wikipedia.org/wiki/中文数字). Written Chinese has no word
# spaces, so a token made only of number characters is one number run and a
# token mixing numbers with prose is kept whole.
def test_chinese_mandarin_cardinals_follow_cldr_rules():
    cases = {
        "零": "0",
        "〇": "0",
        "一": "1",
        "两": "2",
        "五": "5",
        "九": "9",
        "十": "10",
        "十一": "11",
        "十九": "19",
        "二十": "20",
        "九十九": "99",
        "一百": "100",
        "一百零三": "103",
        "二百": "200",
        "两百": "200",
        "五百〇三": "503",
        "千": "1000",
        "一千": "1000",
        "一千二百三十四": "1234",
        "一万二千三百四十五": "12345",
        "十万": "100000",
        "十二万": "120000",
        "一百万": "1000000",
        "三百五十万": "3500000",
        "一亿": "100000000",
        "一亿零三": "100000003",
        "一亿零三万": "100030000",
        "一亿五千万": "150000000",
        "一亿二千三百四十五万六千七百八十九": "123456789",
        "百亿": "10000000000",
        "万亿": "1000000000000",
        "一万亿": "1000000000000",
        "一二三": "123",            # digit by digit, as in the English mode
        "二零二六": "2026",
        "一零一": "101",
    }
    for words, expected in cases.items():
        assert normalize(words, numbers="zh") == expected


def test_chinese_malformed_and_ambiguous_forms_are_preserved():
    for phrase in (
        "十十", "十百", "百百", "九百百", "千千", "千百", "两百千",
        "二十三百", "三千二千", "十二百",
        "万万", "亿亿", "亿万", "一亿万", "一万万", "万万亿",
        "零一", "零零", "零五", "零百", "零一百",
        "零十", "一百零十", "一百零零三", "一万零万",
        "一百二三", "三七二十一", "二兆", "第一",
    ):
        assert normalize(phrase, numbers="zh") == phrase


def test_chinese_colloquial_truncations_read_formally():
    # Informal short forms are read as their formal composition, not as the
    # colloquial value (二百五 is slang for 250 but formally reads 205).
    assert normalize("二百五", numbers="zh") == "205"
    assert normalize("三百二", numbers="zh") == "302"
    assert normalize("二万三", numbers="zh") == "20003"


def test_chinese_mixed_prose_tokens_are_not_split():
    cases = {
        "我有一百二十三块钱。": "我有一百二十三块钱",
        "第三名": "第三名",
        "十二月": "十二月",
        "星期一": "星期一",
        "百分之三十": "百分之三十",
        "三百元": "三百元",
    }
    for text, expected in cases.items():
        assert normalize(text, numbers="zh") == expected


def test_chinese_unicode_and_number_punctuation():
    assert normalize("一百二十三！", numbers="zh") == "123"
    assert normalize("　二千零二十　", numbers="zh") == "2020"
    assert normalize("１２３４", numbers="zh") == "1234"
    assert normalize("１,２３４", numbers="zh") == "1234"
    assert normalize("1,234", numbers="zh") == "1234"
    assert normalize("1.234", numbers="zh") == "1 234"


def test_chinese_numbers_are_opt_in_versioned_and_wer_cer_equivalent():
    words = "一千二百三十四"
    numeric = "1234"
    assert normalize(words) == words
    assert normalize(words, numbers=False) == words
    assert normalize(words, numbers=True) == words
    assert normalizer_version(numbers="zh") == "1+numbers-zh.1"
    assert normalizer_version() == "1"
    assert normalizer_version(numbers="en") == "1+numbers-en.1"
    assert normalizer_version(numbers="tr") == "1+numbers-tr.2"
    assert normalizer_version(numbers="es") == "1+numbers-es.1"
    assert normalizer_version(numbers="de") == "1+numbers-de.1"
    assert normalizer_version(numbers="it") == "1+numbers-it.2"
    assert normalizer_version(numbers="id") == "1+numbers-id.1"
    assert normalizer_version(numbers="pt-BR") == "1+numbers-pt-BR.1"
    assert normalizer_version(numbers="hi") == "1+numbers-hi.2"
    assert normalizer_version(numbers="ms") == "1+numbers-ms.1"
    assert normalize(words, numbers="zh") == normalize(numeric, numbers="zh")
    assert wer(words, numeric, numbers="zh") == 0
    assert cer(words, numeric, numbers="zh") == 0
    # Opting into Chinese must leave the other published languages isolated.
    assert normalize("twenty one", numbers="zh") == "twenty one"
    assert normalize("dua puluh satu", numbers="zh") == "dua puluh satu"
    assert normalize("तेईस", numbers="zh") == "तेईस"


def test_run_stt_applies_chinese_and_records_version(tmp_path):
    with wave.open(str(tmp_path / "a.wav"), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(16000)
        w.writeframes(b"\x00\x00" * 16000)
    manifest = tmp_path / "m.csv"
    manifest.write_text(
        "id,path,reference,language,license,source\n"
        "a,a.wav,我有 一千二百三十四 块钱。,zh,MIT,author-written MIT test\n",
        encoding="utf-8",
    )
    items, problems = load_manifest(manifest)
    assert problems == []

    rows = run_stt(lambda path, language: "我有 1234 块钱。", items, numbers="zh")
    assert summarize(rows)["zh"]["wer"] == 0
    assert summarize(rows)["zh"]["cer"] == 0
    _, json_path = write_results(tmp_path / "out", "fake", rows, environment_info())
    saved = json.loads(pathlib.Path(json_path).read_text(encoding="utf-8"))
    assert saved["meta"]["normalizer_version"] == "1+numbers-zh.1"

# Japanese (kanji) cardinals. Sources checked for the word tables and the
# composition rules: Unicode CLDR Japanese number system data
# (https://github.com/unicode-org/cldr/blob/main/common/rbnf/ja.xml), CLDR's
# number-formatting specification
# (https://unicode.org/reports/tr35/tr35-numbers.html), and Japanese numeral
# rules (https://ja.wikipedia.org/wiki/漢数字). Written Japanese has no word
# spaces, so a token made only of number characters is one number run and a
# token mixing numbers with prose is kept whole; kana readings are outside
# scope. Written and checked by the contributor against the sources; a fluent
# Japanese speaker has not reviewed it.
def test_japanese_kanji_cardinals_follow_cldr_rules():
    cases = {
        "零": "0",
        "〇": "0",
        "一": "1",
        "四": "4",
        "九": "9",
        "十": "10",
        "十一": "11",
        "二十": "20",
        "二十三": "23",
        "九十九": "99",
        "百": "100",
        "二百": "200",
        "二百五": "205",
        "三百二": "302",
        "千": "1000",
        "一千": "1000",
        "五千": "5000",
        "一万": "10000",
        "一万二千三百四十五": "12345",
        "一億": "100000000",
        "十億": "1000000000",
        "一億二千三百四十五万六千七百八十九": "123456789",
        "一兆": "1000000000000",
        "五百兆": "500000000000000",
        "二兆三": "2000000000003",
        "一二三": "123",            # digit by digit, as in the English mode
        "二〇二六": "2026",
        "一〇一": "101",
        "二千零二十": "2020",
    }
    for words, expected in cases.items():
        assert normalize(words, numbers="ja") == expected


def test_japanese_malformed_and_ambiguous_forms_are_preserved():
    for phrase in (
        "十十", "十百", "百百", "千千",
        "万万", "億億", "兆兆", "一億万", "万億", "億万",
        "二十三百", "三千二千", "十二百",
        "零一", "零零", "零五", "零百", "零一百",
        "零十", "一百零十", "一千零零三", "一万零万",
        "二零二六", "一零一",
        "一百二三", "第一",
    ):
        assert normalize(phrase, numbers="ja") == phrase


def test_japanese_kana_and_mixed_tokens_are_not_normalized():
    for phrase in (
        "にじゅうさん", "さんじゅう", "ろく", "二十さん", "に十",
        "二十三歳", "第三", "五兆円", "明治二十三年",
    ):
        assert normalize(phrase, numbers="ja") == phrase


def test_japanese_unicode_and_number_punctuation():
    assert normalize("二十三！", numbers="ja") == "23"
    assert normalize("　二十　", numbers="ja") == "20"
    assert normalize("１２３４", numbers="ja") == "1234"
    assert normalize("１,２３４", numbers="ja") == "1234"
    assert normalize("1,234", numbers="ja") == "1234"
    assert normalize("1.234", numbers="ja") == "1 234"
    assert normalize("二〇二六年", numbers="ja") == "二〇二六年"  # mixed stays whole


def test_japanese_numbers_are_opt_in_versioned_and_wer_cer_equivalent():
    words = "一万二千三百四十五"
    numeric = "12345"
    assert normalize(words) == words
    assert normalize(words, numbers=False) == words
    assert normalize(words, numbers=True) == words
    assert normalizer_version(numbers="ja") == "1+numbers-ja.1"
    assert normalizer_version() == "1"
    assert normalizer_version(numbers="en") == "1+numbers-en.1"
    assert normalizer_version(numbers="tr") == "1+numbers-tr.2"
    assert normalizer_version(numbers="ms") == "1+numbers-ms.1"
    assert normalize(words, numbers="ja") == normalize(numeric, numbers="ja")
    assert wer(words, numeric, numbers="ja") == 0
    assert cer(words, numeric, numbers="ja") == 0
    # ja is isolated from the other languages
    assert normalize("twenty one", numbers="ja") == "twenty one"
    assert normalize("dua puluh satu", numbers="ja") == "dua puluh satu"
    assert normalize("两百", numbers="ja") == "两百"


def test_run_stt_applies_japanese_and_records_version(tmp_path):
    with wave.open(str(tmp_path / "a.wav"), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(16000)
        w.writeframes(b"\x00\x00" * 16000)
    manifest = tmp_path / "m.csv"
    manifest.write_text(
        "id,path,reference,language,license,source\n"
        "a,a.wav,私は 二十三 歳です。,ja,MIT,author-written MIT test\n",
        encoding="utf-8",
    )
    items, problems = load_manifest(manifest)
    assert problems == []

    rows = run_stt(lambda path, language: "私は 23 歳です。", items, numbers="ja")
    assert summarize(rows)["ja"]["wer"] == 0
    assert summarize(rows)["ja"]["cer"] == 0
    _, json_path = write_results(tmp_path / "out", "fake", rows, environment_info())
    saved = json.loads(pathlib.Path(json_path).read_text(encoding="utf-8"))
    assert saved["meta"]["normalizer_version"] == "1+numbers-ja.1"


# Standard French cardinal rules follow the ICU RBNF source at this exact
# revision. No fluent French speaker reviewed this contribution.
# https://github.com/unicode-org/icu/blob/664a72ac0b2d9e2b7682781d339842fce6494fe3/icu4c/source/data/rbnf/fr.txt
def test_french_cardinals_follow_icu_rules():
    cases = {
        "zéro": "0",
        "un": "1",
        "deux": "2",
        "neuf": "9",
        "dix": "10",
        "onze": "11",
        "seize": "16",
        "dix-sept": "17",
        "dix-huit": "18",
        "dix-neuf": "19",
        "vingt": "20",
        "vingt et un": "21",
        "trente-deux": "32",
        "cinquante-neuf": "59",
        "soixante": "60",
        "soixante et un": "61",
        "soixante-dix": "70",
        "soixante et onze": "71",
        "soixante-douze": "72",
        "soixante-dix-neuf": "79",
        "quatre-vingts": "80",
        "quatre-vingt-un": "81",
        "quatre-vingt-dix": "90",
        "quatre-vingt-dix-neuf": "99",
        "cent": "100",
        "cent un": "101",
        "deux cents": "200",
        "deux cent un": "201",
        "neuf cent quatre-vingt-dix-neuf": "999",
        "mille": "1000",
        "mille un": "1001",
        "deux mille vingt-six": "2026",
        "cent mille": "100000",
        "un million": "1000000",
        "deux millions trois cent mille": "2300000",
        "un milliard deux millions trois mille quatre": "1002003004",
        "un billion": "1000000000000",
        "un billiard": "1000000000000000",
        (
            "neuf cent quatre-vingt-dix-neuf billiards "
            "neuf cent quatre-vingt-dix-neuf billions "
            "neuf cent quatre-vingt-dix-neuf milliards "
            "neuf cent quatre-vingt-dix-neuf millions "
            "neuf cent quatre-vingt-dix-neuf mille "
            "neuf cent quatre-vingt-dix-neuf"
        ): "999999999999999999",
    }
    for words, expected in cases.items():
        assert normalize(words, numbers="fr") == expected


@pytest.mark.parametrize(("phrase", "expected"), [
    ("deux cents millions", "200000000"),
    ("quatre-vingts millions", "80000000"),
    ("deux cent quatre-vingts millions", "280000000"),
    ("deux cents milliards", "200000000000"),
    ("deux cents billions", "200000000000000"),
    ("deux cents billiards", "200000000000000000"),
    ("deux cent mille", "200000"),
    ("quatre-vingt mille", "80000"),
    ("deux cent quatre-vingt mille", "280000"),
    ("quatre-vingt-un millions", "81000000"),
    ("deux cent un millions", "201000000"),
    ("deux cent millions", None),
    ("quatre-vingt millions", None),
    ("deux cents mille", None),
    ("quatre-vingts mille", None),
    ("deux cent quatre-vingts mille", None),
])
def test_french_scale_agreement(phrase, expected):
    # Académie française distinguishes numeric mille from noun scales:
    # https://dictionnaire-academie.fr/article/QDL057
    assert normalize(phrase, numbers="fr") == (
        normalize(phrase) if expected is None else expected
    )


def test_french_malformed_and_unsupported_forms_are_preserved():
    for phrase in (
        "vingt et deux",
        "soixante onze",
        "quatre-vingts-un",
        "deux cents un",
        "un mille",
        "zéro mille",
        "un milliards",
        "deux million",
        "deux millions trois millions",
        "deux milliards trois billions",
        "millions",
        "premier",
        "première",
        "deuxième",
        "bonjour",
    ):
        assert normalize(phrase, numbers="fr") == normalize(phrase)


def test_french_numbers_are_opt_in_versioned_and_preserve_decimal_commas():
    words = "un million deux cent mille"
    numeric = "1200000"
    assert normalize(words) == words
    assert normalize(words, numbers=False) == words
    assert normalize("vingt et un", numbers=True) == "vingt et un"
    assert normalizer_version(numbers="fr") == "1+numbers-fr.2"
    assert normalizer_version() == "1"
    assert normalize(words, numbers="fr") == normalize(numeric, numbers="fr")
    assert normalize("TOTAL : QUATRE-VINGT-DIX-NEUF !", numbers="fr") == "total 99"
    assert normalize("un deux trois", numbers="fr") == "123"
    assert normalize("vingt trente", numbers="fr") == "20 30"
    assert normalize("un livre", numbers="fr") == "1 livre"
    assert normalize("1,234", numbers="fr") == "1,234"
    assert wer(words, numeric, numbers="fr") == 0
    assert cer(words, numeric, numbers="fr") == 0


def test_run_stt_applies_french_and_records_version(tmp_path):
    with wave.open(str(tmp_path / "a.wav"), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(16000)
        w.writeframes(b"\x00\x00" * 16000)
    manifest = tmp_path / "m.csv"
    manifest.write_text(
        "id,path,reference,language,license,source\n"
        "a,a.wav,Il a vingt et un ans.,fr,MIT,author-written MIT test\n",
        encoding="utf-8",
    )
    items, problems = load_manifest(manifest)
    assert problems == []

    rows = run_stt(lambda path, language: "Il a 21 ans.", items, numbers="fr")
    assert summarize(rows)["fr"]["wer"] == 0
    assert summarize(rows)["fr"]["cer"] == 0
    _, json_path = write_results(tmp_path / "out", "fake", rows, environment_info())
    saved = json.loads(pathlib.Path(json_path).read_text(encoding="utf-8"))
    assert saved["meta"]["normalizer_version"] == "1+numbers-fr.2"


def test_telugu_number_words_and_metrics():
    # Spellings follow Unicode CLDR Telugu RBNF and native-speaker verification.
    examples = [
        ("సున్నా", "0"),
        ("ఒకటి", "1"),
        ("రెండు", "2"),
        ("పది", "10"),
        ("పదకొండు", "11"),
        ("పంతొమ్మిది", "19"),
        ("ఇరవై", "20"),
        ("ఇరవై మూడు", "23"),
        ("ఇరవైమూడు", "23"),
        ("తొంభై తొమ్మిది", "99"),
        ("వంద", "100"),
        ("నూరు", "100"),
        ("నూట పది", "110"),
        ("నూట ఇరవై మూడు", "123"),
        ("రెండు వందలు", "200"),
        ("రెండొందలు", "200"),
        ("మూడు వందల నలభై ఐదు", "345"),
        ("వేయి", "1000"),
        ("వెయ్యి", "1000"),
        ("రెండు వేలు", "2000"),
        ("రెండు వేల ఐదు వందలు", "2500"),
        ("పది వేలు", "10000"),
        ("లక్ష", "100000"),
        ("రెండు లక్షల యాభై వేలు", "250000"),
        ("కోటి", "10000000"),
        ("రెండు కోట్ల ఐదు లక్షలు", "20500000"),
        ("తొంభై తొమ్మిది కోట్ల తొంభై తొమ్మిది లక్షల తొంభై తొమ్మిది వేల తొమ్మిది వందల తొంభై తొమ్మిది", "999999999"),
    ]
    for words, digits in examples:
        assert normalize(words, numbers="te") == digits
        assert wer(words, digits, numbers="te") == 0
        assert cer(words, digits, numbers="te") == 0


def test_telugu_number_guards_and_version():
    assert normalizer_version(numbers="te") == "1+numbers-te.1"
    assert normalize("ఇరవై మూడు") == "ఇరవై మూడు"
    assert normalize("మూడు నాలుగు", numbers="te") == "3 4"
    # Ordinals, collectives, fractions, and malformed scales stay untouched.
    for phrase in (
        "మొదటి",
        "రెండవ",
        "వందవ",
        "వేలకొద్దీ",
        "సగం",
        "శాతం",
        "వేయి లక్ష",
        "లక్ష లక్ష",
        "లక్ష కోటి",
        "వంద వంద",
    ):
        assert normalize(phrase, numbers="te") == normalize(phrase)


def test_run_stt_applies_telugu_and_records_version(tmp_path):
    with wave.open(str(tmp_path / "a.wav"), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(16000)
        w.writeframes(b"\x00\x00" * 16000)
    manifest = tmp_path / "m.csv"
    manifest.write_text(
        "id,path,reference,language,license,source\n"
        "a,a.wav,రెండు లక్షల యాభై వేలు,te,MIT,author-written MIT test\n",
        encoding="utf-8",
    )
    items, problems = load_manifest(manifest)
    assert problems == []

    rows = run_stt(lambda path, language: "250000", items, numbers="te")
    assert summarize(rows)["te"]["wer"] == 0
    assert summarize(rows)["te"]["cer"] == 0
    _, json_path = write_results(tmp_path / "out", "fake", rows, environment_info())
    saved = json.loads(pathlib.Path(json_path).read_text(encoding="utf-8"))
    assert saved["meta"]["normalizer_version"] == "1+numbers-te.1"


def test_arabic_cardinal_number_words_and_metrics():
    # The word forms follow CLDR's Arabic spellout data and standard Modern
    # Standard Arabic number agreement: the dual forms (ألفان, مئتان), the
    # accusative forms a transcript produces (ألفًا, عشرين) and the unit before
    # the tens (واحد وعشرون). No external word list is bundled at runtime.
    # https://raw.githubusercontent.com/unicode-org/cldr/main/common/rbnf/ar.xml
    examples = [
        ("صفر", "0"), ("واحد", "1"), ("اثنان", "2"), ("ثلاثة", "3"),
        ("أربعة", "4"), ("خمسة", "5"), ("ستة", "6"), ("سبعة", "7"),
        ("ثمانية", "8"), ("تسعة", "9"), ("عشرة", "10"), ("أحد عشر", "11"),
        ("اثنا عشر", "12"), ("ثلاثة عشر", "13"), ("تسعة عشر", "19"),
        ("عشرون", "20"), ("واحد وعشرون", "21"), ("مائة", "100"),
        ("مائة وخمسة", "105"), ("ثلاثمائة", "300"), ("مئتان", "200"),
        ("ألف", "1000"), ("ألفان", "2000"), ("ثلاثة آلاف", "3000"),
        ("أحد عشر ألفًا", "11000"), ("مائة ألف", "100000"),
        ("مليون", "1000000"), ("مليونان", "2000000"),
        ("ثلاثة ملايين", "3000000"), ("مليار", "1000000000"),
        ("تريليون", "1000000000000"), ("ألفان وخمسمائة", "2500"),
        ("تسعمائة وتسعة وتسعون", "999"),
    ]
    for text, expected in examples:
        assert normalize(text, numbers="ar") == expected
    assert normalize("واحد وعشرون طالبا", numbers="ar") == "21 طالبا"
    assert normalize("خمسة وعشرون ألف ريال", numbers="ar") == "25000 ريال"
    # Arabic-Indic digits become ASCII digits with any number option.
    assert normalize("١٢٣", numbers="ar") == "123"

    # The ة-less unit forms that go with a feminine noun, the unit in front of a
    # hundred written as two words, and the conjunction وأحد, which folding
    # would otherwise turn into the number واحد.
    assert normalize("ثماني عشرة", numbers="ar") == "18"
    assert normalize("ثلاث سنوات", numbers="ar") == "3 سنوات"
    assert normalize("خمس دقائق", numbers="ar") == "5 دقائق"
    assert normalize("ثلاث مائة", numbers="ar") == "300"
    assert normalize("ذهب وأحد الأشخاص", numbers="ar") == "ذهب وأحد الأشخاص"
    assert normalize("وأحد عشر", numbers="ar") == "11"
    # Two cardinals in a row stay two numbers, and a word that only looks like
    # the head of "أحد عشر" is left alone.
    assert normalize("ثلاثة أربعة", numbers="ar") == "3 4"
    assert normalize("أحد الأشخاص", numbers="ar") == "أحد الأشخاص"
    assert normalizer_version(numbers="ar") == "1+numbers-ar.1"
    assert normalize("واحد وعشرون", numbers=False) == "واحد وعشرون"
    assert wer("خمسة وعشرون", "25", numbers="ar") == 0
    assert cer("خمسة وعشرون", "25", numbers="ar") == 0
