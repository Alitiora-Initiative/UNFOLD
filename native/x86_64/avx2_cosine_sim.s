.intel_syntax noprefix
.text
.p2align 4
.globl avx2_cosine_similarity
.type avx2_cosine_similarity, @function
avx2_cosine_similarity:
    vxorps ymm2, ymm2, ymm2
    vxorps ymm3, ymm3, ymm3
    vxorps ymm4, ymm4, ymm4
    xor eax, eax
    mov rcx, rdx
    shr rcx, 3
    test rcx, rcx
    jz .Lscalar
.Lvector:
    vmovups ymm0, YMMWORD PTR [rdi + rax*4]
    vmovups ymm1, YMMWORD PTR [rsi + rax*4]
    vfmadd231ps ymm2, ymm0, ymm1
    vfmadd231ps ymm3, ymm0, ymm0
    vfmadd231ps ymm4, ymm1, ymm1
    add rax, 8
    dec rcx
    jnz .Lvector
    vextractf128 xmm5, ymm2, 1
    vaddps xmm2, xmm2, xmm5
    vhaddps xmm2, xmm2, xmm2
    vhaddps xmm2, xmm2, xmm2
    vextractf128 xmm5, ymm3, 1
    vaddps xmm3, xmm3, xmm5
    vhaddps xmm3, xmm3, xmm3
    vhaddps xmm3, xmm3, xmm3
    vextractf128 xmm5, ymm4, 1
    vaddps xmm4, xmm4, xmm5
    vhaddps xmm4, xmm4, xmm4
    vhaddps xmm4, xmm4, xmm4
.Lscalar:
    cmp rax, rdx
    jae .Lfinish
.Ltail:
    vmovss xmm0, DWORD PTR [rdi + rax*4]
    vmovss xmm1, DWORD PTR [rsi + rax*4]
    vmulss xmm5, xmm0, xmm1
    vaddss xmm2, xmm2, xmm5
    vmulss xmm5, xmm0, xmm0
    vaddss xmm3, xmm3, xmm5
    vmulss xmm5, xmm1, xmm1
    vaddss xmm4, xmm4, xmm5
    inc rax
    cmp rax, rdx
    jb .Ltail
.Lfinish:
    vxorps xmm6, xmm6, xmm6
    ucomiss xmm3, xmm6
    jbe .Lzero
    ucomiss xmm4, xmm6
    jbe .Lzero
    vmulss xmm5, xmm3, xmm4
    vsqrtss xmm5, xmm5, xmm5
    vdivss xmm0, xmm2, xmm5
    vzeroupper
    ret
.Lzero:
    vxorps xmm0, xmm0, xmm0
    vzeroupper
    ret
.size avx2_cosine_similarity, .-avx2_cosine_similarity
.section .note.GNU-stack,"",@progbits
