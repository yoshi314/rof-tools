# Builds the two C libraries that the Python scripts load (Windows: .dll instead of .so; README.md, "Windows", also has ways without make).
#   make          both
#   make slz      librofslz.so:   fast unpacking (rof_slz.py works without it, only slowly)
#   make cloth    librofcloth.so: cloth and hair physics (rof_cloth.py, rof_scene.py)
#   make clean    remove both
# Another compiler or other options: make CC=clang CFLAGS=-O3

CC     = gcc
CFLAGS = -O2

ifeq ($(OS),Windows_NT)
EXT    = dll
SHARED = -shared -static-libgcc
else
EXT    = so
SHARED = -shared -fPIC
endif

all: slz cloth
slz: librofslz.$(EXT)
cloth: librofcloth.$(EXT)

librofcloth.$(EXT): LDLIBS = -lm

# Written under another name first, so that a failed build leaves the old library in place
librof%.$(EXT): rof_%.c
	$(CC) $(CPPFLAGS) $(CFLAGS) $(SHARED) $(LDFLAGS) -o $@.tmp $< $(LDLIBS)
	mv -f $@.tmp $@

clean:
	rm -f librofslz.$(EXT) librofcloth.$(EXT) librofslz.$(EXT).tmp librofcloth.$(EXT).tmp

.PHONY: all slz cloth clean
