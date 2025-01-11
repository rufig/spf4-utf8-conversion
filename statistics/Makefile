
MAKEFLAGS += --no-builtin-rules
.SUFFIXES : # delete the default suffixes .POSIX:
.ONESHELL :
.DELETE_ON_ERROR :

.DEFAULT_GOAL := info


repo.dir ?= ../../spf/

data.dir ?= data/

D = $(data.dir)


.PHONY : info
info : ; $(info D=$(D))


$(D) : ; mkdir -p $@

$(D)file.list : | $(D)
	git -C $(repo.dir) log --format='' --name-only --diff-filter=A | sort --unique  > $@

$(D)file-ext.list : $(D)file.list
	grep --only-matching --perl-regexp '\.?[^./]+$$' $< | sort --unique  > $@

$(D)file-ext-cnt.list : $(D)file.list
	grep --only-matching --perl-regexp '\.?[^./]+$$' $< | sort | uniq --count | sort --numeric-sort --reverse  > $@


.PHONY : file-ext
file-ext : $(D)file-ext.list $(D)file-ext-cnt.list
