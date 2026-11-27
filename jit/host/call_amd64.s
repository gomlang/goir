#include "textflag.h"
TEXT ·invoke(SB),NOSPLIT,$0-24
    MOVQ entry+0(FP), AX
    MOVQ words+8(FP), DI
    MOVQ DI, CX
    CALL AX
    MOVQ AX, ret+16(FP)
    RET

TEXT ·flush(SB),NOSPLIT,$0-16
    RET
