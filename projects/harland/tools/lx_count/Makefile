CC = tcc

count: main.o libcount.a
	$(CC) -static -o $@ main.o libcount.a

libcount.a: count.o
	$(AR) rcs $@ $<

main.o count.o: count.h

check: count
	./count hello.txt > result.json
	python3 verify.py

.PHONY: check
