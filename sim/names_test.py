#!/usr/bin/env python3
"""Names of songs for the Library (os/src/libtags.h): each kind of tag as programs write it, then thousands of damaged files.
names_test.py [AMOUNT]: seconds, or so many damaged files (1000000x); SEED= other damage"""
import os
import subprocess
import sys
import tempfile
from pathlib import Path

import id3
from tagged import FIELDS, ape, flac, id3v1, id3v2, m4a, ogg, wav, wma

HERE = Path(__file__).resolve().parent
subprocess.run(["make", "-s", "-C", HERE, "names"], check=True)
SEED = os.environ.get("SEED", "1")
ENV = {**os.environ, "ASAN_OPTIONS": "detect_leaks=0"}
ALL = dict(title="Für Elise", artist="Ludwig van Beethoven", band="Berliner Philharmoniker", album="Größte Hits – Vol. 2", genre="Classical", track="3/12", disc="2/2")
FAR = dict(title="Группа крови 🎵", artist="日本語の歌手", band="Κώστας Μαρτάκης", album="שלום עולם", genre="เพลงไทย", track="7", disc="1")
SOUND = b"\xff\xfb\x90\x64" + bytes(413)
SOUND *= 12

cases = []


def case(what, data, **said):
    cases.append((what, data, tuple(str(said.get(k, 0 if k in ("track", "disc") else "")).split("/")[0] for k in FIELDS)))


def few(d, *k): return {f: d[f] for f in k}


BASIC = few(ALL, "title", "artist", "album")
for version, ways in ((2, (id3.latin, id3.utf16)), (3, (id3.latin, id3.utf16)), (4, (id3.latin, id3.utf16, id3.utf16be, id3.utf8))):
    for text in ways:
        for said in (ALL, FAR):
            if text is id3.latin:
                if said is FAR:
                    continue
                said = {**ALL, "album": "Größte Hits"}
            what = f"ID3v2.{version}, {text.__name__}"
            case(what, id3v2(said, version, text, SOUND), **said)
            case(what + ", zeros put in", id3v2(said, version, text, SOUND, zeros=True), **said)
            case(what + " behind a cover", id3v2(said, version, text, SOUND, cover=300000, pad=99), **said)
case("ID3v2.3, more about the tag", id3v2(ALL, 3, sound=SOUND, more=b"\0\0\0\6\0\0\0\0\0\0"), **ALL)
case("ID3v2.4, more about the tag", id3v2(ALL, 4, sound=SOUND, more=b"\0\0\0\6\1\0"), **ALL)
case("ID3v2.4 with a footer, then ID3v1", id3v2(few(ALL, "artist"), 4, sound=SOUND, footer=True) + id3v1("Old title", "Old artist", "Old album", 5, 17), title="Old title", artist=ALL["artist"], album="Old album", genre="Rock", track=5)
case("ID3v2.4, sizes as in version 3", id3v2({**BASIC, "genre": "x" * 60, "track": "4"}, 4, id3.utf8, SOUND, cover=5000, plain=True), **BASIC, genre="x" * 60, track=4)
case("ID3v2.4, sizes twice", id3.tag(4, "TIT2", id3.size7(6) + id3.latin("Title"), "TALB", id3.size7(6) + id3.latin("Album"), bits=1) + SOUND, title="Title", album="Album")
case("ID3v2.4, two artists", id3.tag(4, "TPE1", id3.utf8("One\0Two"), "TIT2", id3.utf8("Title")) + SOUND, title="Title", artist="One")
case("two ID3v2 tags", id3v2(few(ALL, "artist"), 3) + id3v2(few(ALL, "title"), 3, sound=SOUND), **few(ALL, "title", "artist"))
case("a cover of 3 MB first", id3v2(BASIC, 3, sound=SOUND, cover=3000000), **BASIC)
case("other frames first", id3.tag(3, *("TXXX", id3.latin("x" * 300)) * 40, "TIT2", id3.latin("Title")) + SOUND, title="Title")
case("in packed form: none is better than garbage", id3.tag(4, "TIT2", b"\0\0\0\x10x\x9c\xf3H", bits=9) + SOUND)
for said, means in (("17", "Rock"), ("(17)", "Rock"), ("(8)", "Jazz"), ("(17)Hard stuff", "Hard stuff"), ("(17)(8)", "Rock"), ("0", "Blues"), ("79", "Hard Rock"), ("(255)", ""), ("Jazz", "Jazz"), ("2 Step", "2 Step"), ("80s", "80s"), ("(Dance)", "(Dance)")):
    case(f"genre {said}", id3v2(dict(title="T", genre=said), 3, sound=SOUND), title="T", genre=means)
GENRES = """Blues,Classic Rock,Country,Dance,Disco,Funk,Grunge,Hip-Hop,Jazz,Metal,New Age,Oldies,Other,Pop,R&B,Rap,Reggae,Rock,Techno,Industrial,
Alternative,Ska,Death Metal,Pranks,Soundtrack,Euro-Techno,Ambient,Trip-Hop,Vocal,Jazz & Funk,Fusion,Trance,Classical,Instrumental,Acid,House,Game,
Sound Clip,Gospel,Noise,Alternative Rock,Bass,Soul,Punk,Space,Meditative,Instrumental Pop,Instrumental Rock,Ethnic,Gothic,Darkwave,
Techno-Industrial,Electronic,Pop-Folk,Eurodance,Dream,Southern Rock,Comedy,Cult,Gangsta,Top 40,Christian Rap,Pop & Funk,Jungle,Native American,
Cabaret,New Wave,Psychedelic,Rave,Showtunes,Trailer,Lo-Fi,Tribal,Acid Punk,Acid Jazz,Polka,Retro,Musical,Rock & Roll,Hard Rock"""
for number, means in enumerate(GENRES.replace("\n", "").split(",") + [""]):
    case(f"genre {number}", SOUND + id3v1("T", "A", "B", 1, number), title="T", artist="A", album="B", genre=means, track=1)
case("blanks around", id3v2(dict(title="  Title ", artist=" ", track=" 04 "), 3, sound=SOUND), title="Title", track=4)
case("a long name", id3v2(dict(title="ä" * 200), 3, sound=SOUND), title="ä" * 39)
case("ID3v1", SOUND + id3v1("Für Elise", "Beethoven", "Hits", 9, 32), title="Für Elise", artist="Beethoven", album="Hits", genre="Classical", track=9)
case("ID3v1 without a number, in UTF-8", SOUND + id3v1("Für Elise", "Κώστας", "Hits", code="utf-8"), title="Für Elise", artist="Κώστας", album="Hits")
case("ID3v1, full fields", SOUND + id3v1("t" * 30, "a" * 30, "b" * 30, 1, 0), title="t" * 30, artist="a" * 30, album="b" * 30, genre="Blues", track=1)
for said in (ALL, FAR):
    case("APE", SOUND + ape(said), **said)
    case("APE without a header", SOUND + ape(said, header=False), **said)
    case("APE with a cover, and ID3v1", SOUND + ape(said, cover=70000) + id3v1("Old title", "Old", "Old", 5, 17), **said)
    case("Monkey's Audio", b"MAC \x96\x0f\0\0" + SOUND + ape(said), **said)
    case("FLAC", flac(said, SOUND), **said)
    case("FLAC, a cover first", flac(said, SOUND, cover=400000), **said)
    case("FLAC, nothing behind it", flac(said, last=True), **said)
    case("FLAC behind ID3v2", id3v2(few(ALL, "genre"), 3) + flac({k: v for k, v in said.items() if k != "genre"}, SOUND), **{**said, "genre": ALL["genre"]})
    case("Ogg", ogg(said, SOUND), **said)
    case("Ogg, a cover first", ogg({}, SOUND, more=["METADATA_BLOCK_PICTURE=" + "A" * 200000] + [f"{k}={v}" for k, v in zip(("TITLE", "ARTIST", "ALBUM ARTIST", "ALBUM", "GENRE", "TRACKNUMBER", "DISCNUMBER"), said.values())]), **said)
    case("Ogg, in short pages", ogg(said, SOUND, more=["COMMENT=" + "x" * 3000], page=765), **said)
    case("M4A", m4a(said, SOUND), **said)
    case("M4A, the names at its end", m4a(said, bytes(300000), first=False), **said)
    case("M4A, long sound first", m4a(said, bytes(300000), first=False, long=True), **said)
    case("M4A, a cover first", m4a(said, SOUND, cover=200000), **said)
    case("WMA", wma(said, SOUND), **said)
    case("WMA, a cover first", wma(said, SOUND, cover=60000), **said)
    case("WAV with an ID3 tag", wav({}, bytes(100000), tag=id3v2(said, 3)), **said)
    case("WAV with an ID3 tag, large letters", wav({}, bytes(100001), tag=id3v2(said, 4, id3.utf8), kind=b"ID3 "), **said)
from mp4 import box
case("M4A as QuickTime has it, number for the genre", m4a(dict(title="T", genre=17), meta=box), title="T", genre="Rock")
case("M4A, a short name last", m4a(dict(artist="A", genre="Pop"), first=False).replace(b"\0\0\0\x3afree" + bytes(50), b""), artist="A", genre="Pop")
case("WMA, numbers", wma(dict(title="T", track=12, disc=2)), title="T", track=12, disc=2)
INFO = few(ALL, "title", "artist", "album", "genre", "track")
case("WAV", wav(INFO, bytes(50000)), **INFO)
case("WAV, names first", wav(INFO, first=True), **INFO)
case("WAV in Latin-1", wav({k: v.encode("latin1") for k, v in dict(title="Für Elise", artist="Björk").items()}), title="Für Elise", artist="Björk")
case("comments without a sense", flac({}, SOUND, more=["TITLE", "=x", "", "ARTIST=A", "TITLE=T", "TITLE=other"]), title="T", artist="A")
# all other names that programs write, of every kind of tag: none of them may be taken for one that is wanted
OTHERS = """BUF CNT COM CRA CRM ETC EQU GEO IPL LNK MCI MLL PIC POP REV RVA SLT STC TBP TCM TCP TCR TDA TDY TEN TFT TIM TKE TLA TLE TMT TOA TOF TOL TOR TOT TP3 TP4
TPB TRC TRD TS2 TSA TSC TSI TSP TSS TST TT1 TT3 TXT TXX TYE UFI ULT WAF WAR WAS WCM WCP WPB WXX AENC APIC ASPI COMM COMR ENCR EQUA EQU2 ETCO GEOB GRID IPLS
LINK MCDI MLLT OWNE PRIV PCNT POPM POSS RBUF RVAD RVA2 RVRB SEEK SIGN SYLT SYTC TBPM TCMP TCOM TCOP TDAT TDEN TDLY TDOR TDRC TDRL TDTG TENC TEXT TFLT TIME TIPL
TIT1 TIT3 TKEY TLAN TLEN TMCL TMED TMOO TOAL TOFN TOLY TOPE TORY TOWN TPE3 TPE4 TPRO TPUB TRDA TRSN TRSO TSIZ TSOA TSOP TSOT TSO2 TSOC TSRC TSSE TSST TXXX TYER
UFID USER USLT WCOM WCOP WOAF WOAR WOAS WORS WPAY WPUB WXXX GRP1 MVNM MVIN PCST TCAT TDES TGID TKWD WFED XSOA XSOP XSOT XDOR RGAD NCON ZXXX
VERSION PERFORMER COPYRIGHT LICENSE ORGANIZATION DESCRIPTION DATE LOCATION CONTACT ISRC COMPOSER LYRICIST CONDUCTOR ENSEMBLE ENCODER ENCODED-BY ENCODING COMMENT
TRACKTOTAL TOTALTRACKS TRACKC DISCTOTAL TOTALDISCS DISCC COMPILATION LYRICS UNSYNCEDLYRICS ARTISTSORT ALBUMSORT ALBUMARTISTSORT TITLESORT COMPOSERSORT ARTISTS
ALBUMARTISTS REPLAYGAIN_TRACK_GAIN REPLAYGAIN_TRACK_PEAK REPLAYGAIN_ALBUM_GAIN REPLAYGAIN_ALBUM_PEAK REPLAYGAIN_REFERENCE_LOUDNESS R128_TRACK_GAIN R128_ALBUM_GAIN
MUSICBRAINZ_TRACKID MUSICBRAINZ_ALBUMID MUSICBRAINZ_ARTISTID MUSICBRAINZ_ALBUMARTISTID MUSICBRAINZ_RELEASEGROUPID MUSICBRAINZ_RELEASETRACKID MUSICBRAINZ_WORKID
MUSICBRAINZ_DISCID MUSICBRAINZ_ALBUMSTATUS MUSICBRAINZ_ALBUMTYPE RELEASETYPE RELEASESTATUS RELEASECOUNTRY METADATA_BLOCK_PICTURE COVERART COVERARTMIME BPM MOOD
KEY INITIALKEY LANGUAGE MEDIA LABEL CATALOGNUMBER BARCODE YEAR ORIGINALDATE ORIGINALYEAR SUBTITLE DISCSUBTITLE GROUPING WORK MOVEMENT MOVEMENTNAME MOVEMENTTOTAL
SHOWMOVEMENT PUBLISHER REMIXER ARRANGER ENGINEER PRODUCER DJMIXER MIXER WEBSITE ASIN SCRIPT ACOUSTID_ID ACOUSTID_FINGERPRINT CUESHEET LOG RATING FMPS_RATING
FMPS_PLAYCOUNT PLAYCOUNT EAN UPC EAN/UPC INDEX INTROPLAY FILE TOOL_NAME TOOL_VERSION ITUNNORM ITUNSMPB ACCURATERIPDISCID SOURCE SOURCEMEDIA STYLE THEME TEMPO URL WWW
PART PARTNUMBER SOLOISTS RECORDINGDATE CDDB PROVIDER PROFILE QUALITY CUE_TRACK01_TITLE CHAPTER001 CHAPTER001NAME ALBUM_DYNAMIC_RANGE DYNAMIC_RANGE
IDAY ICMT ITOO IWRT IGRP ILYR IENC IDES IALBS COVR CPIL PGAP TMPO RTNG STIK HDLR FREE ---- APID CPRT DESC LDES SONM SOAR SOAL SOAA SOCO SOSN PURD CATG KEYW TVSH TVES
TVSN TVEN TVNN PLID ATID CNID GEID SFID CMID AKID XID OWNR MEAN NAME DATA MVHD TRAK MDAT META UDTA FTYP WIDE SKIP
ICOP ICRD IENG ISFT ISRF ITCH IMED IKEY ISBJ ICMS IDIM IDPI ILGT IPLT ISHP IARL ICRP ICNT IDIT ISMP ILNG IRTD ISTR IWRI IMUS IFRM ISTD IWEB
FMT FACT CUE SMPL INST BEXT IXML LIST PEAK JUNK CART DISP ACID STRC PAD AFSP PLST LTXT NOTE LABL WAVL SLNT
COMPOSER PUBLISHER PROVIDER PROVIDERRATING PROVIDERSTYLE ENCODEDBY ENCODINGSETTINGS ENCODINGTIME PICTURE LYRICS_SYNCHRONISED MEDIACLASSPRIMARYID MEDIACLASSSECONDARYID
UNIQUEFILEIDENTIFIER WMCONTENTID WMCOLLECTIONID WMCOLLECTIONGROUPID SHAREDUSERRATING CONTENTDISTRIBUTOR CONTENTGROUPDESCRIPTION ARTISTSORTORDER ALBUMSORTORDER
TITLESORTORDER BEATSPERMINUTE PERIOD WRITER SETSUBTITLE PARENTALRATING PROMOTIONURL AUTHORURL ORIGINALARTIST ORIGINALALBUMTITLE ORIGINALLYRICIST ORIGINALRELEASEYEAR
ORIGINALFILENAME ORIGINALRELEASETIME TOOLNAME TOOLVERSION RADIOSTATIONNAME USERWEBURL VIDEOHEIGHT DRM TRACKINGID ALBUMCOVERURL
FSDKVERSION FSDKNEEDED BR ICECONFORMANCETEMPLATE KVALUE RAGELEVEL IPT UNGROUPED""".split()
assert len(OTHERS) > 400
case("names that are not wanted", flac({}, SOUND, more=[f"{n}=wrong {n}" for n in OTHERS] + [f"{n}=7" for n in OTHERS] + ["ALBUM=last"]), album="last")
case("nothing", SOUND)
case("empty", b"")
case("one byte", b"I")
case("a tag longer than the file", id3v2(ALL, 3)[:60], title=ALL["title"])

if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as t:
        paths = []
        for i, (what, data, said) in enumerate(cases):
            paths.append(Path(t) / f"{i:03}")
            paths[-1].write_bytes(data)
        out = subprocess.run([HERE / "names", *paths], capture_output=True, text=True, env=ENV)
        assert not out.returncode, out.stdout + out.stderr
        bad, most = 0, 0
        for (what, data, said), line in zip(cases, out.stdout.split("\n")):
            *found, reads = line.split("\t")
            most = max(most, int(reads))
            if tuple(found) != said:
                bad += 1
                print(f"FAILED  {what}\n  is     {found}\n  wanted {list(said)}")
        assert len(out.stdout.split("\n")) == len(cases) + 1
        if not bad:
            print(f"ok    names of songs: {len(cases)} files, each found in {most} reads or less")
        small = [p for p in paths if p.stat().st_size < 80000]
        p = subprocess.run([HERE / "names", "-" + (sys.argv[1] if len(sys.argv) > 1 else "1000000x"), SEED, *small], capture_output=True, text=True, env=ENV)
        print(p.stdout.strip() or "FAILED  damaged files")
        if p.returncode:
            print(p.stderr[-3000:])
        sys.exit(bad > 0 or p.returncode != 0)
