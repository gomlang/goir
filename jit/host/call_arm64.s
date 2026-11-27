#include "textflag.h"
TEXT ·invoke(SB),NOSPLIT,$0-24
    MOVD entry+0(FP), R2
    MOVD words+8(FP), R0
    CALL (R2)
    MOVD R0, ret+16(FP)
    RET

// Follow the architectural sequence in Arm ARM DDI 0487. Step sizes
// are the data and instruction minimum line sizes reported by CTR_EL0.
TEXT ·flush(SB),NOSPLIT,$0-16
    MOVD start+0(FP), R0
    MOVD end+8(FP), R1
    MRS CTR_EL0, R2
    UBFX $16, R2, $4, R3
    MOVD $4, R4
    LSL R3, R4, R3
    SUB $1, R3, R5
    BIC R5, R0, R6
data:
    WORD $0xd50b7b26 // DC CVAU, X6
    ADD R3, R6
    CMP R1, R6
    BLO data
    WORD $0xd5033b9f // DSB ISH
    AND $15, R2, R2
    LSL R2, R4, R3
    SUB $1, R3, R5
    BIC R5, R0, R6
instruction:
    WORD $0xd50b7526 // IC IVAU, X6
    ADD R3, R6
    CMP R1, R6
    BLO instruction
    WORD $0xd5033b9f // DSB ISH
    WORD $0xd5033fdf // ISB
    RET
