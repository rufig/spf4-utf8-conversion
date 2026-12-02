#!/bin/sh

# Call this script from ".git/hooks/commit-msg" (or make a symlink)
# Example:
#   .githooks/commit-msg.trailer.sh "$@"

# See-also: https://www.reddit.com/r/cursor/comments/1quln22/comment/o3pakjo/

COMMIT_MSG_FILE="$1"

# Count how many Co-authored-by trailers use <cursoragent@cursor.com>
COUNT=$(grep -cE "^Co-authored-by: .+ <cursoragent@cursor\.com>$" "$COMMIT_MSG_FILE")

# Only strip the generic "Cursor" trailer if there is more than 1 Cursor trailer
if [ "$COUNT" -gt 1 ]; then
   # Remove the generic "Co-authored-by: Cursor <cursoragent@cursor.com>" line
   # Uses a temporary file for cross-platform compatibility (macOS & Linux)
   grep -vE '^Co-authored-by: Cursor <cursoragent@cursor\.com>$' "$COMMIT_MSG_FILE" > "${COMMIT_MSG_FILE}.tmp" && \
   mv "${COMMIT_MSG_FILE}.tmp" "$COMMIT_MSG_FILE"
fi
