"""Role names for the rewrite. Each alias is the carrier type; the comment is the role."""

from collections.abc import Callable

OrigPath = str # path in the source repository
NewPath = str # path stored after the rename
FoldedPath = str # casefold for a full repo path
FoldedBase = str # casefold of a basename only
FoldedIndex = dict[FoldedPath, NewPath]
BaseIndex = dict[FoldedBase, list[NewPath]]
PathIndex = tuple[FoldedIndex, BaseIndex]
Component = str # one path component, a directory name or a basename

BlobId = str # 40 hex object id of a git blob
Mode = str # git file mode, such as 100644 or 120000
BlobBytes = bytes # undecoded contents of one file
RawTag = str # the marker "raw"
RawMarker = tuple[RawTag, BlobBytes] # ("raw", unpacked payload)
BlobRef = BlobId | RawMarker
BlobReader = Callable[[BlobId], BlobBytes]
Entries = dict[OrigPath, tuple[BlobId, Mode]] # source tree
TreeItems = dict[OrigPath, tuple[BlobRef, Mode]] # tree after unpack, before the final rename
Finished = dict[NewPath, tuple[BlobRef, Mode]] # renamed tree, blob id or raw marker
Rendered = dict[NewPath, tuple[BlobBytes, Mode]] # rewritten tree
ContentId = str # sha1 hex of file bytes, without the git blob header
TreeMeta = dict[NewPath, tuple[Mode, ContentId]] # stored path to mode and content id

FileText = str # decoded text of one file
SourceLine = bytes # one undecoded source line
Charset = str # codec name used to decode, such as cp1251 or sjis-win
EncaName = str # answer from enca, such as windows-1251 or unknown
Kind = str # "text" or "binary"
Classified = tuple[Kind, FileText] | tuple[Kind, None] # ("text", decoded) or ("binary", None)
ParentFiles = dict[NewPath, FileText] # stored path to rewritten text of the first parent

IncludeOperand = str # path written in INCLUDE, REQUIRE, or S" ... INCLUDED
Lookup = tuple[NewPath, bool] # stored path, and whether the operand keeps its leading tilde

StampRcs = str # YYYY/MM/DD HH:MM:SS written into a fresh $Date$ or $Id$
AuthorName = str # author name copied from the commit
ShortHash = str # after- plus 7 hex, or after-0000000
AuthorDate = str # git raw date: unix timestamp, a space, and the zone
MessageText = str # decoded commit message
MessageBytes = bytes # commit message bytes, UTF-8 or Windows-1251
RenamePath = tuple[OrigPath, NewPath] # path before the rename, path stored afterward

CommitId = str # 40 hex commit id
TreeId = str # 40 hex id of a git tree
Mark = int # git-filter-repo mark number
DropTarget = str # kept commit id, or "" when the dropped commit has no ancestor
DropMap = dict[CommitId, DropTarget]
CommitMap = dict[CommitId, CommitId] # source commit id to mirror commit id; 40 zeros means dropped
MapText = str # commit-map file text, including the "old new" header line

ListName = str # file name under rewrite/lists, such as remove.txt
ArchiveAction = str # "unpack" or "remove"
