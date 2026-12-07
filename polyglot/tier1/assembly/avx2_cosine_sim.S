.text
.p2align 4
.globl avx2_cosine_similarity
.type avx2_cosine_similarity,@function
# float avx2_cosine_similarity(const float *a, const float *b, size_t n)
# System V AMD64: rdi=a, rsi=b, rdx=n, xmm0=result.
# Requires AVX2 and FMA. Inputs must be finite IEEE-754 float values.
avx2_cosine_similarity:
    testq %rdx, %rdx
    jz .Lzero

    vxorps %ymm0, %ymm0, %ymm0
    vxorps %ymm1, %ymm1, %ymm1
    vxorps %ymm2, %ymm2, %ymm2
    xorq %r8, %r8
    movq %rdx, %rcx
    andq $-8, %rcx

.Lvector_loop:
    cmpq %rcx, %r8
    jae .Lreduce
    vmovups (%rdi,%r8,4), %ymm3
    vmovups (%rsi,%r8,4), %ymm4
    vfmadd231ps %ymm4, %ymm3, %ymm0
    vfmadd231ps %ymm3, %ymm3, %ymm1
    vfmadd231ps %ymm4, %ymm4, %ymm2
    addq $8, %r8
    jmp .Lvector_loop

.Lreduce:
    vextractf128 $1, %ymm0, %xmm5
    vaddps %xmm5, %xmm0, %xmm0
    vhaddps %xmm0, %xmm0, %xmm0
    vhaddps %xmm0, %xmm0, %xmm0

    vextractf128 $1, %ymm1, %xmm5
    vaddps %xmm5, %xmm1, %xmm1
    vhaddps %xmm1, %xmm1, %xmm1
    vhaddps %xmm1, %xmm1, %xmm1

    vextractf128 $1, %ymm2, %xmm5
    vaddps %xmm5, %xmm2, %xmm2
    vhaddps %xmm2, %xmm2, %xmm2
    vhaddps %xmm2, %xmm2, %xmm2

.Lscalar_tail:
    cmpq %rdx, %r8
    jae .Lfinish
    vmovss (%rdi,%r8,4), %xmm3
    vmovss (%rsi,%r8,4), %xmm4
    vfmadd231ss %xmm4, %xmm3, %xmm0
    vfmadd231ss %xmm3, %xmm3, %xmm1
    vfmadd231ss %xmm4, %xmm4, %xmm2
    incq %r8
    jmp .Lscalar_tail

.Lfinish:
    sqrtss %xmm1, %xmm1
    sqrtss %xmm2, %xmm2
    mulss %xmm2, %xmm1
    vxorps %xmm5, %xmm5, %xmm5
    ucomiss %xmm5, %xmm1
    je .Lzero
    divss %xmm1, %xmm0
    vzeroupper
    ret

.Lzero:
    vxorps %xmm0, %xmm0, %xmm0
    vzeroupper
    ret
.size avx2_cosine_similarity, .-avx2_cosine_similarity

.section .note.GNU-stack,"",@progbits
