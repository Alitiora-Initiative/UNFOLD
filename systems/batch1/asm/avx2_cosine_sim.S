.text
.globl unfold_avx2_dot_cosine
.type unfold_avx2_dot_cosine, @function
/*
 * float unfold_avx2_dot_cosine(const float *a, const float *b, size_t n)
 * System V AMD64: rdi=a, rsi=b, rdx=n; result in xmm0.
 * Caller guarantees AVX2+FMA support, finite values and valid 32-bit arrays.
 */
unfold_avx2_dot_cosine:
    testq %rdx, %rdx
    jz .Lzero

    vxorps %ymm0, %ymm0, %ymm0
    vxorps %ymm1, %ymm1, %ymm1
    vxorps %ymm2, %ymm2, %ymm2
    xorq %rcx, %rcx

.Lvector_loop:
    leaq 8(%rcx), %r8
    cmpq %rdx, %r8
    ja .Lreduce
    vmovups (%rdi,%rcx,4), %ymm3
    vmovups (%rsi,%rcx,4), %ymm4
    vfmadd231ps %ymm3, %ymm4, %ymm0
    vfmadd231ps %ymm3, %ymm3, %ymm1
    vfmadd231ps %ymm4, %ymm4, %ymm2
    addq $8, %rcx
    jmp .Lvector_loop

.Lreduce:
    vextractf128 $1, %ymm0, %xmm3
    vaddps %xmm3, %xmm0, %xmm0
    vhaddps %xmm0, %xmm0, %xmm0
    vhaddps %xmm0, %xmm0, %xmm0

    vextractf128 $1, %ymm1, %xmm3
    vaddps %xmm3, %xmm1, %xmm1
    vhaddps %xmm1, %xmm1, %xmm1
    vhaddps %xmm1, %xmm1, %xmm1

    vextractf128 $1, %ymm2, %xmm3
    vaddps %xmm3, %xmm2, %xmm2
    vhaddps %xmm2, %xmm2, %xmm2
    vhaddps %xmm2, %xmm2, %xmm2

.Lscalar_tail:
    cmpq %rdx, %rcx
    jae .Lfinish
    vmovss (%rdi,%rcx,4), %xmm3
    vmovss (%rsi,%rcx,4), %xmm4
    vfmadd231ss %xmm3, %xmm4, %xmm0
    vfmadd231ss %xmm3, %xmm3, %xmm1
    vfmadd231ss %xmm4, %xmm4, %xmm2
    incq %rcx
    jmp .Lscalar_tail

.Lfinish:
    vmulss %xmm2, %xmm1, %xmm1
    vxorps %xmm3, %xmm3, %xmm3
    vucomiss %xmm3, %xmm1
    je .Lzero
    sqrtss %xmm1, %xmm1
    divss %xmm1, %xmm0
    vzeroupper
    ret

.Lzero:
    vxorps %xmm0, %xmm0, %xmm0
    vzeroupper
    ret
.size unfold_avx2_dot_cosine, .-unfold_avx2_dot_cosine

.section .note.GNU-stack,"",@progbits
