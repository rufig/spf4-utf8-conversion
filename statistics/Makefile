# GNU Make configuration
MAKEFLAGS += --no-builtin-rules
.SUFFIXES:          # - no default suffixes
.POSIX:             # - posix-compatible mode
.ONESHELL:          # - not more than one shell per recipe
.DELETE_ON_ERROR:   # - remove the target file on any error while performing a recipe

.DEFAULT_GOAL := info


# Recipes


repo.dir ?= ../../spf/

data.dir ?= data/

D = $(data.dir)


.PHONY : info
info : ; $(info info, data.dir: $(data.dir))


$(D) : ; mkdir -p $@

$(D)file.list : | $(D)
	git -C $(repo.dir) log --format='' --name-only --diff-filter=A | sort --unique  > $@

$(D)file-ext.list : $(D)file.list
	grep --only-matching --perl-regexp '\.?[^./]+$$' $< | sort --unique  > $@

$(D)file-ext-cnt.list : $(D)file.list
	grep --only-matching --perl-regexp '\.?[^./]+$$' $< | sort | uniq --count | sort --numeric-sort --reverse  > $@


.PHONY : file-ext
file-ext : $(D)file-ext.list $(D)file-ext-cnt.list
