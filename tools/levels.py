"""Which of the folders that lie in each other tell something about what is in them. On a computer an album may be the ninth: Documents and Settings,
the user, My Documents, My Music, iTunes, iTunes Music, the artist, the album. Nobody has named the first six, and on the player each of them would be
one more to open.

Only the names count. So a song gets to the same place each time, wherever its folders lie by then."""
import re

from storage import plain


def names(text):
    return {plain(name.strip()) for name in text.split(",")}


USERS = {"users", "documents and settings", "dokumente und einstellungen"}  # in them is a folder for each user, which has any name

# Names that only Windows, iTunes and macOS give: Windows XP does in the language of the person
THEIRS = names("""
My Documents, My Music, My Pictures, My Videos, My eBooks, OneDrive, Windows.old, iTunes, iTunes Media, iTunes Music, Media.localized,
Eigene Dateien, Eigene Dokumente, Eigene Musik, Eigene Bilder, Eigene Videos, Mes documents, Ma musique, Mes images, Mes vidéos,
Mis documentos, Mi música, Mis imágenes, Mis vídeos,
Os meus documentos, Meus documentos, A minha música, As minhas músicas, Minhas músicas, As minhas imagens, Minhas imagens, Os meus vídeos, Meus vídeos,
Mijn documenten, Mijn muziek, Mijn afbeeldingen, Mijn video's, Mine dokumenter, Min musik, Mine billeder, Mine videoer,
Mina dokument, Mina bilder, Mina videoklipp, Min musikk, Mine bilder, Mine videoklipp,
Omat tiedostot, Omat musiikkitiedostot, Omat kuvatiedostot, Omat videotiedostot, Moje dokumenty, Moja muzyka, Moje obrazy, Moje wideo,
Moji dokumenti, Moja glazba, Moje slike, Documentele mele, Muzica mea, Belgelerim, Müziğim, Müziklerim, Resimlerim, Videolarım,
Dokumen saya, Musik saya, Gambar saya, Video saya, Мои документы, Моя музыка, Мои рисунки, Мои видеозаписи,
Мої документи, Моя музика, Мої малюнки, Мої відеозаписи, Τα έγγραφά μου, Η μουσική μου, Οι εικόνες μου, Τα βίντεό μου,
המסמכים שלי, המוזיקה שלי, המוסיקה שלי, התמונות שלי, הווידאו שלי, マイ ドキュメント, マイ ミュージック, マイ ピクチャ, マイ ビデオ, 我的文档, 我的音乐, 我的图片, 图片收藏, 我的视频,
我的文件, 我的音樂, 我的圖片, 我的影片, 내 문서, 내 음악, 내 그림, 내 비디오
""")

# Since Vista, in OneDrive and with Linux such a folder has a plain name, in English or in the language of the person, and somebody may have given it to one of
# their own, too. "Photos" and "Books" come from this player
WORDS = names("""
Documents, Music, Pictures, Videos, Movies, Media, Photos, Books, Dokumente, Musik, Bilder, Musique, Images, Vidéos,
Documentos, Música, Imágenes, Vídeos, Músicas, Imagens, Documenti, Musica, Immagini, Video, Documenten, Muziek, Afbeeldingen, Video's,
Dokumenter, Billeder, Videoer, Videoklip, Dokument, Videoklipp, Musikk, Tiedostot, Asiakirjat, Musiikki, Kuvat, Videot,
Dokumenty, Muzyka, Obrazy, Wideo, Hudba, Obrázky, Videa, Videá, Filmy, Dokumentumok, Zene, Zenék, Képek, Videók, Dokumenti, Glazba, Slike, Videozapisi,
Documente, Muzică, Imagini, Belgeler, Müzik, Resimler, Videolar, Dokumen, Gambar, Tài liệu, Nhạc, Ảnh, Hình ảnh,
Документы, Музыка, Изображения, Рисунки, Видео, Документи, Музика, Зображення, Малюнки, Відео, Έγγραφα, Μουσική, Εικόνες, Βίντεο,
מסמכים, מוזיקה, מוסיקה, תמונות, וידאו, المستندات, الموسيقى, الصوتيات, الصور, الفيديوهات, المرئيات, เอกสาร, เพลง, ดนตรี, รูปภาพ, วิดีโอ,
ドキュメント, 音楽, ミュージック, 画像, ピクチャ, ビデオ, 文档, 音乐, 图片, 视频, 文件, 音樂, 圖片, 影片, 視訊, 문서, 음악, 사진, 그림, 비디오, 동영상
""")

# Where a stick or a disk without a name appears
NUMBER = re.compile(r"(/run)?/media/[^/]+/([0-9a-f]{4}-[0-9a-f]{4}|[0-9a-f]{16}|[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12})", re.I)


def own_name(folder):
    """What a folder is called that somebody wants to have on the player; "" if it has no name"""
    path = folder.resolve()
    return "" if NUMBER.fullmatch(str(path)) else path.name


def made(folders, at):
    """Behind those that a computer has made itself, if there are any from this one on; and whether one of them has a name that only a computer gives"""
    sure = False
    while at < len(folders):
        name = plain(folders[at])
        if name in USERS:
            at, sure = at + 2, True
        elif name in THEIRS or name.startswith("onedrive - "):  # with the name of a company
            at, sure = at + 1, True
        elif not name or name in WORDS:
            at += 1
        else:
            break
    return at, sure


def named(folders):
    """Those of the folders on the way to a file that are to be on the player, too: the ones that somebody has named. The first of them is what the person wants
    to have, or "" if that has no name. At the top also those are left out that only look as if a computer had made them, as "Music" in "Old PC". Further down
    such a plain name has to be beside a sure one, as where somebody keeps all of an older computer: "Kids/Videos/Music" says something"""
    kept, at = [], 0
    while at < len(folders):
        end, sure = made(folders, at)
        if end > at and (sure or at < 2):
            at = end
        else:
            kept.append(folders[at])
            at += 1
    return tuple(kept)
