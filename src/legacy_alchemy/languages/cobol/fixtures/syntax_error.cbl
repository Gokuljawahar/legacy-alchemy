       IDENTIFICATION DIVISION.
       PROGRAM-ID. BROKEN01.
       DATA DIVISION.
       WORKING-STORAGE SECTION.
       01  WS-A                    PIC X(4).
       PROCEDURE DIVISION.
       1000-START.
           MOVE TO TO TO.
           IF IF THEN ELSE ELSE
           PERFORM 2000-NEXT.
       2000-NEXT.
           CALL 'NEXTPGM'
           GOBACK.
