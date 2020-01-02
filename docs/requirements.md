# Requirements for a UTF-8 mirror of rufig/spf

Rewrite the history of [rufig/spf](https://github.com/rufig/spf) so that every text file is UTF-8, line endings are LF, selected archives are unpacked, and selected binaries are removed. Then import new commits from the source into the mirror, and later import new commits from the mirror back to the source.

## Repositories

- Source: [rufig/spf](https://github.com/rufig/spf). The rewrite reads this repository and does not modify it. Its encodings stay as they are.
- Current mirror: [rufig/spf4-utf8](https://github.com/rufig/spf4-utf8). It shares history with the source through `4dddec0f`. On 2019-09-03 five mirror-only commits converted the tip (`FRM -- fix line endings`, `FRM -- auto-convert encoding to UTF-8 via enca`, two declaration fixes, `DOC policy -- require UTF-8 in this repository`). Later source commits were copied on top of that. Every commit before those `FRM` commits still stores the original bytes.
- The new mirror is a new history produced from the source. It is not a fast-forward of today's `spf4-utf8`. The five mirror-only commits are not replayed: the conversion becomes part of every commit, and the policy sentence stays out of old revisions.

```mermaid
flowchart LR
  sourceRepo[rufig_spf]
  rewrite[Full history rewrite]
  mirror[UTF-8 mirror]
  forward[Forward import of new source commits]
  reverse[Reverse import later]
  sourceRepo --> rewrite --> mirror
  sourceRepo --> forward --> mirror
  mirror --> reverse --> sourceRepo
```

Only `master` is rewritten into the target repository. Tags whose commit is reachable from `master` are kept and point at the rewritten commit. Tags on other branches, and branches other than `master`, stay out.

## R0. Interactive first run

The first conversion is interactive. It applies only decisions already recorded in the scripts and file lists. When it meets something new or undecided, it stops, names the path and the choice that is missing, and leaves the clone unchanged past that point. A person decides, updates the script or the list, and resumes. After the lists cover the whole history, the same run is repeatable without questions. The forward importer uses those lists and stops in the same way when a later source commit introduces a new case.

Known stop points already visible at the tip:

- Text whose encoding is outside the decided set in R2. Encodings that are not in that set include maccyr, quoted-printable, and TeX.

## R1. History rewrite

- Rewrite every commit reachable from the in-scope refs so that each tree satisfies R2–R7.
- Use `git-filter-repo` on a fresh clone. A message callback receives bytes and returns bytes.
- Encoding is a property of each blob at each commit. The same path changes encoding over time: `src/spf_module.f` is UTF-8 in `0dc389b4` and Windows-1251 in `34755ff6`.
- Keep author name, author email, author date, and committer date from the source commit.
- When a rewritten commit has the same tree as its parent, drop it, and record the drop in the commit map (R8). A tag that pointed at a dropped commit moves to the nearest kept ancestor.
- `git filter-repo --refs C..H` is not the incremental importer. A range filter does not attach new commits onto the already rewritten parents.

## R2. Encoding of file contents

Detection order for each blob:

1. Path rules for removal, unpacking, and renaming (R5).
2. Explicit conversions, which override `enca`:
   - `SJIS-WIN` via `iconv` for `devel/~ac/lib/string/bregexp/{BREGEXP.H,BREGEXP_DLL.htm}`. `SJIS` alone produced `¥` where the page has `\`; `SJIS-WIN` is the charset that matched. A file that exists only as `ac-lib3/...` is renamed to `devel/~ac/lib/...` before this conversion (R5). When both paths exist, the `devel/~ac/lib` blob is the one that is kept.
   - `Windows-1252` for `devel/~mlg/ScatColn/ScatteredColonDef.html`. The page declares `iso-8859-1`. Its four `0x97` bytes are em dashes, in `ver. 1 — published in Forth Dimensions` and `ver.2.1 — converted to HTML`, and on the two listing lines. ISO-8859-1 maps `0x97` to a control character. `devel/~clf/fsl/fsl_util.f` stays ISO-8859-1: `enca` reports it as unknown, and its only high byte is `0xD7`, the multiplication sign in `n×m`. `tools/website/index.html`, added in `7f54f253`, is ISO-8859-1: `enca` reports it as unknown, and its only high byte is `0xA9`, the copyright sign in `copyright ©1999-2000`. Later revisions of that page are ASCII.
   - `Windows-1252` quotation marks when `enca` leaves a text blob unknown and every byte at or above `0x80` is `0x91` or `0x92`. Those two bytes are `‘` and `’` in both Windows-1252 and Windows-1251. `docs/papers/forth_coding.txt`, added in `cf368bc1`, is this case: `Comite’ Europe’en de Normalisation`, `!"#$%&’()*+,-./`, and `‘ alpha`. Any other high byte still stops the rewrite.
   - UTF-16LE for `devel/~ac/lib/win/com/samples/ForthGUID.txt`. The file contains NUL bytes, so `enca` reports it as unknown, and `git-filter-repo --replace-text` skips any file with a NUL in the first 8KB. Convert the UTF-16LE text to UTF-8. The terminating NUL is missing; do not invent one in the UTF-8 result. `ForthGUID.bin` stays binary.
   - Forced Windows-1251 for these paths, which `enca` does not classify. A blob on one of these paths that is already valid UTF-8 stays UTF-8; the override is for the other blobs. A file that exists only as `ac-lib3/...` is renamed to `devel/~ac/lib/...` before this conversion (R5). When both paths exist, the `devel/~ac/lib` blob is the one that is kept:
     - `devel/~ac/lib/string/CONV.F`
     - `devel/~ac/lib/win/mm/directshow.f`
     - `devel/~ac/rationale/spf3_trans_dep.f`
     - `devel/~day/hype3/com.f`
     - `devel/~day/wfl/examples/menu.f`
     - `devel/~diver/SPF_FLOATKERN_os.F`
     - `devel/~pinka/lib/BigMath.f`
     - `devel/~pinka/lib/lowercase.f`
     - `devel/~pinka/samples/2004/test/zstack/zstack.immutable.f`
     - `devel/~ygrek/lib/iconv.f`
     - `devel/~ygrek/prog/fhlp/convert.f`
     - `devel/~ygrek/prog/fhlp/convertm.f`
     - `devel/~ygrek/prog/sci/main.f`
     - `devel/~yz/lib/bindata.f`
     - `lib/ext/uppercase.f`
   - Forced CP866 for these paths. `devel/~ygrek/lib/neilbawd/toolbelt.f` is on this list; its high bytes are not Russian text, and a Russian guess mis-reads them. `devel/~mak/CFASM/CPU80486.4TH` is on this list; its CP866 box-drawing bytes are letters in KOI8-R, so `enca` reports KOI8-R:
     - `devel/~ac/lib/win/com/samples/dotnet.f`
     - `devel/~micro/lib/literal.f`
     - `devel/~micro/lib/_oldlib/LITERAL.F`
     - `devel/~pinka/samples/2006/lib/parse-urn.f`
     - `devel/~ygrek/lib/neilbawd/toolbelt.f`
     - `devel/~mak/CFASM/CPU80486.4TH`
3. For everything else that is text, `enca -L russian`. Convert CP1251, IBM866, and KOI8-R to UTF-8 with `enconv` or `iconv`.
4. ASCII and UTF-8 stay in UTF-8. `devel/~ygrek/lib/linux/readline.f` is the named already-UTF-8 example. A second conversion is a defect.
5. Byte-significant literals are rewritten to explicit bytes in their original encoding, and the rest of the file is then converted to UTF-8.

   The `KOI` and `WIN` tables in `devel/~ac/lib/string/CONV.F` are this kind of literal. A line matching `CREATE (WIN|KOI) C" .*",$` is replaced by generated text, 16 codepoints per line. The bytes between `C"` and the next `"` stay as `0xHH C,`. `WIN` comments are the Windows-1251 characters and `KOI` comments are the KOI8-R characters. The shape is:

```
CREATE WIN HERE 0 C,
\ А       Б
  0xC0 C, 0xC1 C,
HERE OVER 1+ - SWAP C!
```

Comments and other prose in that file follow the file encoding.

   In `devel/~pinka/lib/lowercase.f`, `lib/ext/uppercase.f`, and `devel/~ac/lib/string/uppercase.f`, a `[CHAR] X` whose `X` is one Windows-1251 byte and whose line is code is replaced by that byte as `0xHH`. `[CHAR] А` becomes `0xC0`, `[CHAR] Я` becomes `0xDF`, `[CHAR] а` becomes `0xE0`, and `[CHAR] я` becomes `0xFF`. A UTF-8 blob of the same path keeps `[CHAR]` as the character. `lib/ext/uppercase.f` is added that way in `601026a4` (`Do not depend on devel`): `[CHAR] а` and `[CHAR] я` stay. The next commit stores those tests as the bytes `E0` and `FF`, and those become `0xE0` and `0xFF`. These files do not contain a `KOI` or `WIN` table. A `[CHAR]` in a comment stays the character and is converted with the file. `devel/~ac/lib/string/uppercase.f` has that comment on the old definition.

   `devel/~ac/lib/string/mime-decode.f` line 223 keeps the form `S" …"`. It sits in the `(` … `)` comment that begins at line 205, so the phrase is not rewritten to hex. The bytes inside that `S"` are KOI8-R, and the rest of the file is Windows-1251. Those quoted bytes are decoded as KOI8-R, so the UTF-8 text reads `Это тема в кодировке koi8-r без mime-кодирования`. No other line in the tree is a KOI8-R sentence stored inside a Windows-1251 file.

   `devel/~ac/lib/lin/xml/xml.f` at `d5ddf02d` stores one comment as CP866 and the other comments as Windows-1251. `enca` does not name this blob. The CP866 comment is `ниже то же самое, без выделения памяти`. The other comments stay Windows-1251, including `Разбор XML через библиотеку LIBXML2`. A revision of this path that `enca` names stays on that name.

   `devel/~day/wfl/lib/wfunc.f` at `95bfaf05` stores two comments as CP866 and the other comments as Windows-1251. `enca` does not name this blob. The CP866 comments are `расширить знак 16 -> 32` and `отрицательное число`. The other comments stay Windows-1251, including `Получить размер десктопа`. The same two comments are Windows-1251 in the surrounding revisions, which `enca` names.

6. User-visible text is converted as text. That includes GUI captions in `devel/~day/wfl/examples/menu.f`, and the HTML emitters `devel/~ygrek/prog/fhlp/convert.f`, `devel/~ygrek/doc/fhlp/makechm.f`, and `devel/~ygrek/doc/fhlp/index.ru.htm`.

Fail closed. A text blob that is not ASCII, UTF-8, or one of the encodings above is an error and is listed. It is not copied through and it is not guessed. Binaries are identified independently of `enca` (NUL alone is not enough, because UTF-16 text has NULs). Binaries that are not removed in R5 pass through unchanged.

`enca` is the detector. `chardet` stays unused unless `enca` cannot classify a blob the explicit lists also miss.

## R3. Encoding names inside the file

After the bytes are UTF-8, update the declaration that names this file's encoding.

- HTML: `charset=...` in the first 15 lines, case-insensitive, for `Windows-1251`, `iso-8859-1`, and `x-sjis`, becomes `UTF-8`. The `x-sjis` update applies to `BREGEXP_DLL.htm`. `devel/~mlg/COP-93/cop-addendum.html` and `cop93.html` are ASCII and only need the declaration changed.
- HTML that was converted from Windows-1251 and has no charset meta: insert `<meta charset="utf-8"/>`. If the file has a `<head>` element, put the meta immediately after the `<head>` tag. If it has no `<head>`, put the meta immediately after `<html>` in the first 5 lines. Files in this class include `devel/~micro/**/*.htm`, `devel/~mlg/index.html`, `devel/~mlg/MoreBTng/*.htm`, and `devel/~ygrek/doc/fhlp/index.ru.htm`.
- XML: the `encoding=` attribute in the first 3 lines becomes `UTF-8`. Named fixture: `httpd/src/kernel/urimap-rules.f.xml`. Also `*.xsl` and `*.hrc` / `*.HRD` where the declaration is the file's own encoding.
- `tools/doc/parts/html_header_1` is the header pasted into generated HTML. Its `charset=windows-1251` in the first 15 lines becomes `charset=UTF-8`, the same substitution as HTML. The sources it wraps are UTF-8 in the mirror.
- In `*.xsl`, an `xsl:output` `encoding` value of `windows-1251` (either quote, any letter case, anywhere in the file) becomes `UTF-8`. This covers `devel/~ygrek/doc/docbook/xmlhelp2words.xsl`, `xmlhelp2docbook.xsl`, `devel_libs.xsl`, `devel.basic.xsl`, and `devel/~ygrek/prog/web/irc/plugins/frc3.xsl`. An output that already says `UTF-8` or `utf-8` stays.
- Also treat the spelling `cp1251` when it is that declaration (`index.ru.htm` uses it).
- A runtime charset name inside Forth source stays as written (`windows-1251`, `cp1251`, `koi8-r` as words and strings). Replacing the first `windows-1251` in every `.f` file is too broad.
- These paths are the exception: an encoding name that names this file, or the document it generates, becomes `UTF-8`. That is `src/spf_xmlhelp.f` (`S" windows-1251" S" encoding" ATTRIBUTE-OUT`), everything under `devel/~ygrek/doc/docbook/` (the `xmlhelp.f` attribute, the XML declarations, `xsl:output`, and the `htmlhelp.encoding`, `htmlhelp.output.encoding`, and `chunker.output.encoding` parameters in `devel.basic.xsl`), everything under `devel/~ygrek/prog/fhlp/` (`charset=windows-1251` in `convert.f` and `convertm.f`), and `devel/~micro/catalog/1.f` (`charset=windows-1251`).
- `src/spf_error_decoding.f` names the encoding of `lib/SPF.ERR`. That file is UTF-8 in the mirror, so `: ERR-CATALOG-ENCODING ( -- sd ) S" ibm866" ;` becomes `S" utf-8"`. The commit whose subject is `FEA src -- auto-select error messages language` says the same name, and that `ibm866` becomes `utf-8` too.
- Historical revisions of `docs/policy.ru.html` get the declaration update only. The sentence that the mirror requires UTF-8 is not inserted into older commits.

## R4. Line endings

On text blobs, after decoding:

- CRLF and bare CR become LF. `enca` does not report mixed LF/CRLF, and mixed endings already break patch application on `devel/~pinka/lib/win/utf16.f`.
- Trailing spaces, tabs, form feeds (`0x0C`, `^L`), and EOF marks (`0x1A`, `^Z`) on each line are removed. A text file ends with LF (`0x0A`). The forward importer needs both repositories to follow the same rule. In Markdown, two or more trailing spaces are a hard line break. The old Markdown files are under `docs/` and `tools/`, and the only such break is in `docs/ans.en.mdt`, on the six lines that give the ranges of `n`, `+n`, `u`, `d`, `+d`, and `ud`. Each of those lines is turned into a list item by prepending `  - `, and the trailing spaces are then removed.

This transform is skipped for binaries. It is not done with `--replace-text` alone, because that option skips NUL-bearing files and would also skip the UTF-16 text that R2 converts.

## R5. Paths

Apply path rules in the history, at every commit where the path exists. Rewrite the `ac-lib3/` prefix first. Unpack next, then convert the extracted sources with R2–R4.

Each file under `ac-lib3/` keeps its history from before the copy into `devel/~ac/lib/`. In a commit where `devel/~ac/lib/X` is absent, `ac-lib3/X` becomes `devel/~ac/lib/X`. In a commit where `devel/~ac/lib/X` is already present, `ac-lib3/X` is dropped and the blob already at `devel/~ac/lib/X` is kept, including when the two blobs differ. The old path is not named by `REQUIRE`, `INCLUDE`, or `INCLUDED`. The one mention is a sentence in `docs/HACKING.txt` about `./ac-lib3`; that sentence is removed, because the directory is no longer a separate tree. A commit message that contains `ac-lib3/` is updated to `devel/~ac/lib/`. Files that never gained a twin, including `ac-lib3/tools/sample_winapi_list.txt`, `ac-lib3/win/com/samples/cdo5.f`, and `ac-lib3/win/com/samples/oledb.f`, move with the prefix and stay.

When those rules give a file a new name, the same commit's message is updated. The message may contain the file name alone or the file name with a path. A path there may use `\` or `/`, and a first directory that starts with `~` means `devel/`. The replacement uses `/` and the final spelling: `PSOCKET.F` becomes `psocket.f`, and `lib\asm\COPYASM.486` becomes `lib/asm/COPYASM.txt`. A multi-segment path is updated only when the normalized path was added: `LIB\EXT\CASE.F` becomes `lib/ext/case.f`. A path that was never added stays as written. A bare name is updated when every renamed file of that old name receives the same new name. If one old name would be written two different ways, the run stops. A name the path rules do not change stays, including a removed `.exe` or `.dll`, which has no new name. The message is decoded to UTF-8 before this replacement.

Remove these paths: `CVSROOT/`, `devel/~ac/lib/string/bregexp/BREGEXP.DLL`, `devel/~ac/lib/string/spf_regexp.zip`, `ZLIB.DLL`, `SciLexer.dll`, `JPF375C.EXE`, the `devel/~yz/prog/*/*.exe` binaries, `fsaver.scr`, `spf.log`, `IN.LOG`, `oop2.vis.BAK`, `TestFile2.txt`, `devel/~moleg/samples/2007-11-30/att.zip`, `devel/~nn/lib/web/xx`, `devel/~moleg/samples/2007-12-10/results`, and `devel/~micro/wwwlib/index.htm.orig`. An `ac-lib3` copy is dropped when `devel/~ac/lib` already has that file, and moved when it does not (R5).

An empty file is removed from every commit in which its blob is empty. At the tip those files are `devel/~micro/SHEDULER/DISTRIB/IN.LOG` and `devel/~ac/lib/win/com/samples/TestFile2.txt`, whose `ac-lib3/` copy is the same empty blob. `devel/~pinka/model/ipc/process-child.f.xml` is empty in one earlier commit and is removed only from that commit.

Unpack, then delete the archive:

- `devel/~yz/prog/blank/blanksrc.rar` extracts into `devel/~yz/prog/blank/`.
- `devel/~yz/prog/ged/chess.rar` extracts into `devel/~yz/prog/ged/example/`.
- `devel/~yz/prog/xmenu/xmenu-add.rar` is replaced by its contents in `devel/~yz/prog/xmenu/`: `mouse.ico`, `mouse16.ico`, `bmouse16.ico`, `Delete2.ico`, `Recycle.ico`, `Open2.ico`, `xmenu.rc`, `documents.ico`, and `programs.ico`. The `.ico` files are binary and are not recoded. `xmenu.rc` is text.

`*.exe.manifest` files stay. They are referenced by name (`spf4wc.exe.manifest`, `splitter2.exe.manifest`).

`lib/posix/const/.cvsignore` and `src/posix/.cvsignore` become `.gitignore` in the same directory.

`spf_regexp.zip` is removed with the rest of that list. Replacing it with a pointer file is not part of this requirements set. The text files from that archive, `regexp.f` and `pcre.txt`, are present in the tree anyway, as `devel/~ac/lib/string/regexp.f` and `devel/~ac/lib/string/pcre.txt`.

An archive that is absent from the tip of `master`, but is added in some earlier commit, is removed from every commit. `devel/~ac/lib/string/spf_regexp.zip` is one. `ac-lib3/aclib020301.rar`, `ac-lib3/aclib140101.rar`, and `ac-lib3/aclib180101.rar` move to `devel/~ac/lib/` and are still removed, because they are absent from the tip. Archive means `.rar`, `.zip`, `.7z`, `.tar`, `.gz`, `.tgz`, and `.bz2`, in any letter case. An archive that is still in the tip is unpacked, removed, or kept only when a list says so; otherwise the run stops (R0).

Every `.exe` and `.dll` is deleted from the history of `master`, in any letter case. `*.exe.manifest` stays (`devel/~day/wfl/examples/complexsplitter/splitter2.exe.manifest`, `samples/win/spfwc/spf4wc.exe.manifest`). Before deletion, the script writes two lists from `master`:

- Still at the tip: `ac-lib3/string/bregexp/BREGEXP.DLL`. The prefix rewrite places it at `devel/~ac/lib/string/bregexp/BREGEXP.DLL`, and the `.dll` rule then removes it. No `.dll` remains at the tip.
- Added earlier and absent from the tip: `devel/~moleg/lib/JPF375C.EXE`, `devel/~yz/prog/blank/BLANK.EXE`, `devel/~yz/prog/db/db.exe`, `devel/~yz/prog/fres/fres.exe`, `devel/~yz/prog/ged/ged.exe`, `devel/~yz/prog/ripdll/ripdll.exe`, `devel/~yz/prog/xmenu/xmenu.exe`, `devel/~ac/lib/string/bregexp/BREGEXP.DLL`, `devel/~ac/lib/win/arc/gzip/ZLIB.DLL`, `devel/~day/wfl/controls/scintilla/SciLexer.dll`.

A later commit that adds another `.exe` or `.dll` stops the run until that path is appended to the matching list. It is then deleted too.

### Extension case and all-caps names

Lowercase the extension of every path, in every commit. When the basename is also all capitals, that is not the final name: `PSOCKET.F` becomes `psocket.f`. In `src/Makefile`, `common-sources` lists `*.f *.F`. The uppercase pattern matches nothing after this rewrite, so it is removed and the variable lists `*.f`.

If every letter in the basename is uppercase, lowercase the basename too. Digits, hyphens, and underscores stay. `STR2.F` becomes `str2.f`, and `SPF-ASM.F` becomes `spf-asm.f`. A name that begins with `README` or `HACKING` keeps the characters before the extension as written, and only the extension is lowercased: `README.TXT` becomes `README.txt`, `README.EN.txt` stays `README.EN.txt`, and `HACKING.txt` stays `HACKING.txt`. `readme.txt` is already lowercase and stays. `AUTHOR` is written in that spelling, and only the extension is lowercased: `AUTHOR.TXT` and `devel/~mak/author.txt` both become `AUTHOR.txt`.

These paths are not changed at all, neither the basename nor the extension: `lib/SPF.ERR`, `lib/SPF.eng.ERR`, and `tools/debian/README.Debian`.

The explicit rename list wins over the all-caps rule, so `COPYASM.486` becomes `COPYASM.txt` and `SUPPORT.486` becomes `SUPPORT.txt`. `lib/asm/486ASM.DOC` is plain text, so it becomes `lib/asm/486asm.txt`. Inside that file, the references `COPYASM.486` and `SUPPORT.486` become `COPYASM.txt` and `SUPPORT.txt`.

A directory is renamed to lowercase when a source path spells it differently from the stored directory. An all-caps directory whose name is not mentioned in any source file is renamed to lowercase too. On the tip every all-caps directory name is mentioned, so that adds no path. A directory that is not all capitals stays as stored, including when its name is not mentioned: `devel/~mak/OpenFirmware` and `devel/~pinka/samples/2007/httpd/responseA`.

On the tip, a source path spells these directories differently:

- `devel/~micro/AUTOPUSH` → `devel/~micro/autopush`
- `devel/~micro/DELETER` → `devel/~micro/deleter`
- `devel/~mak/LIB` → `devel/~mak/lib`, so `devel/~mak/LIB/KEY` → `devel/~mak/lib/key`
- `devel/~micro/lib/KEY` → `devel/~micro/lib/key`
- `devel/~micro/lib/PARSER` → `devel/~micro/lib/parser`
- `devel/~micro/lib/RAS` → `devel/~micro/lib/ras`
- `devel/~micro/lib/STACK` → `devel/~micro/lib/stack`
- `devel/~nn/lib/win/Controls` → `devel/~nn/lib/win/controls`

These directories are renamed by an explicit decision:

- `devel/~micro/SHEDULER` → `devel/~micro/sheduler`, so `devel/~micro/SHEDULER/DISTRIB/SHEDULER` → `devel/~micro/sheduler/distrib/sheduler`
- `devel/~pinka/samples/2004/spf/MSVCRT` → `devel/~pinka/samples/2004/spf/msvcrt`
- `WIN32FOR` → `Win32For` and `SRC` → `src`, so `devel/~mak/WIN32FOR/SRC/486asm.F` becomes `devel/~mak/Win32For/src/486asm.f`.
- `devel/~mak/LIB/WIN32FOR/X` is handled like `ac-lib3/`. When `devel/~mak/WIN32FOR/X` is absent, the file moves there. When that path is already present, the `LIB/WIN32FOR` file is dropped and the blob already at `devel/~mak/WIN32FOR/X` is kept, including when the two blobs differ. At the tip both copies of `SRC/486asm.F` exist and differ, so the kept file is `devel/~mak/Win32For/src/486asm.f` from `devel/~mak/WIN32FOR/`, and the `LIB/WIN32FOR` copy is absent. The rest of `devel/~mak/LIB/` still becomes `devel/~mak/lib/`.

`devel/~mlg/COP-93`, `devel/~diver/FSL`, and `devel/~mak/CFASM` stay as stored.

A path that is not removed, and that is not on the frozen or explicit rename list, takes the basename rules above. An all-caps directory that is not in `directory-stay.txt` and not covered by `directory-renames.txt` stops the run. The scan of added paths stops on that directory before any commit is rewritten. On current `master`, after the prefix moves, no added path hits that stop.

Include operands are updated to the new spelling. A directory that is already lowercase stays, and a source spelling that differs only in case is rewritten to that stored name (`~MAK` to `~mak`, `~mOleg` to `~moleg`, `lib\EXT` to `lib/ext`). On `master` these renames do not meet an existing directory of the new name.

On `master`, lowercasing extensions and all-caps basenames does not make two paths in the same commit equal.

### Include operands

A path written as its own word is the operand of an implicit `INCLUDE`. `lib\include\float.f` becomes `lib/include/float.f`, and `~diver\dynmem.f` becomes `~diver/dynmem.f`. A path whose first directory name starts with `~` is rooted at `devel/` (`~ac/lib/str2.f` is `devel/~ac/lib/str2.f`). `INCLUDE` parses one name and calls `INCLUDED` (`lib/include/ansi.f`). The same word is the operand of `REQUIRE <word> <path>`, `INCLUDE <path>`, and `S" <text>"`, where `S"` is followed by exactly one space. Those three forms are the same rule.

In those operands, including when the line is commented out, a relative path that resolves is written with `/`. An operand that does not resolve keeps the separators it was written with. An absolute path keeps the separators it was written with. A path is absolute when it names a Windows disk, as in `c:\tmp3\...` and `C:\Users\ac\...`, or when it begins with `\` or `/`. `S" src\win\spf_win_io.f"` becomes `S" src/win/spf_win_io.f"` because that stored path is one this rewrite stores, with or without `INCLUDED` after the quote. The space after `S"` stays that one space.

An include operand is rewritten when its path, after the prefix move and any explicit rename or `description` to `description.txt`, matches a path this rewrite stores, ignoring letter case. The match uses the spelling in `.git/spf4-utf8/ever-added-paths.txt`, written on the fresh clone from every added source path before the history rewrite. The scan reads path names only. An absolute path stays as written. A bare name stays one segment and matches only a file stored at that path. When the path is not in that list, the operand stays as written, separators and letter case included. A path the rules drop, such as a removal-list entry, stays as written. An operand does not stop the run. A file added in a later commit is already in the list, so an earlier operand is spelled in the commit that writes it.

`S" lib\EXT\SPF-ASM.F" INCLUDED` becomes `S" lib/ext/spf-asm.f" INCLUDED` because that stored path is in the list, including in a commit where the file is not yet present. `S" xmlhelp.f" INCLUDED` in `devel/~ygrek/doc/docbook/xmlhelp-helper.f` stays `S" xmlhelp.f" INCLUDED`, because a bare name is not that stored path. The written operand keeps a leading `~` when it had one, so `devel/` is not inserted into the source. An absolute operand keeps the separators it was written with. A token that is not one of these operands is left as written (`KERNEL32.DLL`, `1.E`, `D.R`). `http://` and `https://` operands stay as written.

### Explicit renames

A file whose name is exactly `description`, with no extension, becomes `description.txt`. All 25 such files are under `devel/~moleg/`. None of those directories already contains `description.txt`. A path operand or a path in a commit message that names the file is updated, as in `.\description`. The word `description` in prose stays.

A list of individual files gives an old path and a new path. The list starts with these pairs (the new names are absent at the tip):

- `devel/~micro/calc/calc1` → `devel/~micro/calc/calc1.f`
- `lib/asm/COPYASM.486` → `lib/asm/COPYASM.txt`
- `lib/asm/SUPPORT.486` → `lib/asm/SUPPORT.txt`
- `lib/asm/486ASM.DOC` → `lib/asm/486asm.txt`

The same include operands that name an old path are updated to the new path, with forward slashes. Another pair is added to the list before it is applied. `.486` is already lowercase, so the extension rule does not change these two files; only the list does.

`{filename}` in R6 is the path after the extension change and this list.

## R6. RCS keyword lines

In each blob, expand every bare `$Date$`, `$Revision$`, and `$Id$`. A keyword that is already expanded (`$Date: … $`, `$Revision: … $`, `$Id: … $`) stays as it is. When the rewritten parent file, stored at the same path, already contains an expanded value for that keyword, every bare occurrence in this file uses the first such value. Otherwise every bare occurrence uses one fresh value from this commit. A rename finds no parent text at the new path, so each bare keyword is expanded fresh and `$Id$` names the new path. An already expanded keyword stays, including an `$Id$` that still names the old path. `$Date$`, `$Revision$`, and `$Id$` are kept separate. Comment markers around the keyword stay (`<!-- … -->`, `#`, `\`, `*`, and a leading indent). Example path for `$Date$`: `devel/~clf/fsl/.readme.txt`. `devel/~ygrek/lib/fun/kkv.f` has several bare keywords, and its Forth definitions are `$Date:`, `$Revision:`, and `$Id:` with a colon, so those definitions stay.

The replacement text is:

- `$Date: {dt} $`
- `$Revision: {short_hash} $`
- `$Id: {filename},v {short_hash} {dt} {author} Exp $`

The fields are:

- `{dt}` is the author date of the commit being rewritten, in UTC, as `YYYY/MM/DD HH:MM:SS`.
- `{filename}` is the repository path, with forward slashes.
- `{author}` is the git author name.
- `{short_hash}` is `since-` plus the 7-digit id of the source commit being rewritten, for example `since-601026a`. `$Revision$` and `$Id$` both use this field.

## R7. Commit messages

- A message that is valid UTF-8 stays as it is.
- Any other message is decoded as Windows-1251 and stored as UTF-8.
- A message that is neither is an error and is listed.
- A file name that R5 renames is updated in the message, whether it appears alone or with a path.
- Author and committer identity and dates stay as in the source (R1).
- Replacing `cimpiler` with `compiler`, and stripping `git-svn-id` lines, are out of scope.

## R8. Forward import

A script imports commits that appear on the source after the rewrite.

- It stores a map from source commit id to mirror commit id. The map is the cursor. The cursor is the source commit mapped to the mirror `master` tip, which need not be the last line of the map. If that source commit is not on source `master`, the import stops: the source was rewritten and diverges from the mirror.
- If the mirror index or work tree has uncommitted changes to tracked files, the import stops. This holds for every option, including `--force`.
- `--force` recovers a diverged mirror. The diverged tip is saved as `backup.YYYY-MM-DD.hhhhhhh`: that tip's committer date in UTC, and its 7-digit id. `master` is reset to the newest first-parent ancestor that still maps to a source commit on source `master`, and the import continues from that source commit. If no converging commit exists, the import stops.
- For each new source commit, it applies R2–R7 to that commit's contents and message, and creates the corresponding commit on the mirror with the rewritten parent.
- It copies both author date and committer date from the source commit. `git am --committer-date-is-author-date` does not survive `git am --continue`, so `git am` of a whole patch series is not the mechanism.
- The patch is not decoded as one charset. Headers, messages, already-UTF-8 files, and Windows-1251 files occur in the same patch stream.

## R9. Reverse import, specified now and built after R8

A later script copies new commits from the mirror onto the source. It uses the commit map only as the cursor: a mirror commit that has no source counterpart is imported, and the existing history of the source is left as it is. There is no rewrite of old source commits.

Each imported commit is recoded from UTF-8 to Windows-1251, and only for plain text files. The original per-path encodings are not reconstructed, and the old line endings are not put back.

- A plain text file (Forth sources, `.txt`, and other prose or source that does not declare its own encoding) is recoded from UTF-8 to Windows-1251. Line endings stay LF.
- XML, HTML, and other files that carry their own encoding name stay UTF-8, declaration included. They are copied byte for byte. This covers `*.xml`, `*.html`, `*.htm`, `*.xsl`, `*.hrc`, `*.HRD`, and `tools/doc/parts/html_header_1`.
- Binaries stay as they are.
- Commit messages stay UTF-8.
- The script does not recreate files the rewrite removed, and it does not put unpacked archives back.

## R10. Checks the rewrite must pass

- `src/spf_module.f` at `0dc389b4` stays UTF-8, and at `34755ff6` becomes UTF-8 decoded from Windows-1251, with Russian text intact in both.
- `ScatteredColonDef.html` is UTF-8, declares UTF-8, and the four `0x97` bytes are em dashes.
- `BREGEXP_DLL.htm` is UTF-8, declares UTF-8, and the anchors are `\A`, `\Z`, `\G`.
- `ForthGUID.txt` is UTF-8 text without NUL bytes. `ForthGUID.bin` is unchanged.
- `readline.f` is unchanged apart from the line-ending rule.
- The `CONV.F` tables are explicit bytes in the original encoding, and the surrounding prose is UTF-8. `devel/~ac/lib/string/mime-decode.f` line 223 is still an `S"` string, in UTF-8, and the quoted text is `Это тема в кодировке koi8-r без mime-кодирования`. Live `[CHAR]` of a Windows-1251 character in `lowercase.f` and both `uppercase.f` files is `0xHH`. At `601026a4`, `lib/ext/uppercase.f` is UTF-8 and keeps `[CHAR] а` and `[CHAR] я`.
- Every bare `$Id$`, `$Date$`, and `$Revision$` in a blob is expanded as in R6. A keyword that the rewritten parent already expanded keeps that parent's first value. A fresh `$Revision$` and a fresh `$Id$` use `since-` and the source commit id.
- `urimap-rules.f.xml` declares UTF-8.
- No in-scope text blob fails the R2 classification.
- A commit map exists for every kept source commit, and the forward importer can add one new source commit onto a rewritten clone.
- No two paths in one commit become the same path after extension lowercasing, and an include operand that differed from a file only by letter case matches that file when the file is one this rewrite stores. An operand that does not resolve stays as written. A bare operand is left as written, directories and letters included: `S" xmlhelp.f" INCLUDED` in `devel/~ygrek/doc/docbook/xmlhelp-helper.f` stays `S" xmlhelp.f" INCLUDED`.
- `S" src\win\spf_win_io.f" INCLUDED` uses forward slashes.
- `devel/~ac/lib/STR2.F` is stored as `devel/~ac/lib/str2.f`, `PSOCKET.F` is stored as `psocket.f`, and `S" lib\EXT\SPF-ASM.F" INCLUDED` becomes `S" lib/ext/spf-asm.f" INCLUDED`, with the single space after `S"`. `lib/asm/README.TXT` becomes `lib/asm/README.txt`. `AUTHOR.TXT` and `devel/~mak/author.txt` become `AUTHOR.txt`. `HACKING.txt`, `lib/SPF.ERR`, `lib/SPF.eng.ERR`, and `tools/debian/README.Debian` stay character for character. `devel/~micro/SHEDULER/DISTRIB/IN.LOG` is absent. `devel/~moleg/samples/2007-11-30/att.zip` is absent. `devel/~yz/prog/xmenu/xmenu-add.rar` is absent, and `devel/~yz/prog/xmenu/mouse.ico` is present and unchanged as a binary. `devel/~mak/OpenFirmware` and `devel/~pinka/samples/2007/httpd/responseA` stay as stored. `devel/~mak/WIN32FOR/SRC/486asm.F` is stored as `devel/~mak/Win32For/src/486asm.f`, and `devel/~mak/LIB/WIN32FOR/SRC/486asm.F` is absent at the tip because that target already exists. `devel/~mlg/COP-93`, `devel/~diver/FSL`, and `devel/~mak/CFASM` stay as stored.
- `devel/~micro/calc/calc1`, `lib/asm/COPYASM.486`, and `lib/asm/SUPPORT.486` have the names from the explicit list. `lib/asm/486asm.txt` names `COPYASM.txt` and `SUPPORT.txt`. A commit message that names one of these files uses the new name. No `.exe` or `.dll` remains. `*.exe.manifest` stays.
- `src/spf_xmlhelp.f`, `devel/~ygrek/doc/docbook/`, `devel/~ygrek/prog/fhlp/`, `devel/~micro/catalog/1.f`, and `tools/doc/parts/html_header_1` name `UTF-8` where they named `windows-1251`. `src/spf_error_decoding.f` names `utf-8` as the encoding of `lib/SPF.ERR`, and the commit `FEA src -- auto-select error messages language` does too.

The implementation may use whatever tools are convenient. `git-filter-repo`, `enca` / `enconv`, `iconv` (including `SJIS-WIN`), GNU `sed`, and `unrar` are enough for the rules above. Every archive that is unpacked is `.rar`, and `unrar` extracts it. `.zip` archives are removed, not unpacked.
