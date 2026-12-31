# Builds the two C libraries that the Python scripts load.
#   make          both
#   make slz      librofslz.so:   fast unpacking (rof_slz.py works without it, only slowly)
#   make cloth    librofcloth.so: cloth and hair physics (rof_cloth.py, rof_scene.py)
#   make clean    remove both
# Another compiler or other options: make CC=clang CFLAGS=-O3

CC     = gcc
CFLAGS = -O2

all: slz cloth
slz: librofslz.so
cloth: librofcloth.so

librofcloth.so: LDLIBS = -lm

# Written under another name first, so that a failed build leaves the old library in place
librof%.so: rof_%.c
	$(CC) $(CPPFLAGS) $(CFLAGS) -shared -fPIC $(LDFLAGS) -o $@.tmp $< $(LDLIBS)
	mv -f $@.tmp $@

clean:
	rm -f librofslz.so librofcloth.so librofslz.so.tmp librofcloth.so.tmp

.PHONY: all slz cloth clean
