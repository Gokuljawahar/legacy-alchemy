       CBL CICS('SP,EDF')
       PROCESS NODYNAM,LIB
      * Written for the Legacy Alchemy tests: compiler options before
      * the program must not count as a syntax error.
       IDENTIFICATION DIVISION.
       PROGRAM-ID. OPTDEMO.
       DATA DIVISION.
       WORKING-STORAGE SECTION.
       01 WS-COUNT PIC 9(4) VALUE 0.
       PROCEDURE DIVISION.
       MAIN-PARA.
           PERFORM PROCESS-ITEM
           CALL 'LOGIT' USING WS-COUNT
           GOBACK.
       PROCESS-ITEM.
           ADD 1 TO WS-COUNT.
