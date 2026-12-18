;===============================================================================
; io.asm - note LEDs (74HC595), status LED, bit helpers
; CENG 329 Eight-key musical instrument (MSP430G2553, pure assembly)
;===============================================================================
            .cdecls C,LIST,"msp430.h"
            .include "defs.inc"

            .bss    led_cur, 1              ; pattern now shown on the LEDs

            .text

;-------------------------------------------------------------------------------
; led_write: show pattern R12.b on LED1..LED8 (bit 0 = LED1 = KEY1)
;   Skips the transfer when the pattern is already shown.
;   The 595 receives the MSB first, so after 8 clocks bit n sits on Qn.
;   Changes R12-R14.
;-------------------------------------------------------------------------------
led_write   cmp.b   R12,&led_cur
            jeq     lw_ret
            mov.b   R12,&led_cur
led_force   mov.b   &led_cur,R14
            mov.w   #8,R13
lw_bit      bic.b   #SR_SER,&P2OUT
            bit.b   #BIT7,R14
            jz      lw_clk
            bis.b   #SR_SER,&P2OUT
lw_clk      bis.b   #SR_SRCLK,&P2OUT        ; shift one bit in
            bic.b   #SR_SRCLK,&P2OUT
            rla.b   R14
            dec.w   R13
            jnz     lw_bit
            bis.b   #SR_RCLK,&P2OUT         ; copy all 8 bits to the outputs
            bic.b   #SR_RCLK,&P2OUT
lw_ret      ret

;-------------------------------------------------------------------------------
; status_task: mode status LED on P2.7, called once per tick
;   Free Play: off   Record: on   Playback: ~2 Hz blink   Game: ~4 Hz blink
;   stat_ovr > 0 overrides it with short flashes (warnings).
;-------------------------------------------------------------------------------
status_task tst.w   &stat_ovr
            jz      st_mode
            dec.w   &stat_ovr
            bit.w   #0080h,&stat_ovr        ; 128 ticks on, 128 ticks off
            jmp     st_set
st_mode     mov.w   &mode,R12
            br      st_tab(R12)
st_tab      .word   st_off, st_on, st_slow, st_fast

st_slow     bit.w   #0100h,&tick            ; period 512 ticks = 0.52 s
            jmp     st_set
st_fast     bit.w   #0080h,&tick            ; period 256 ticks = 0.26 s
st_set      jz      st_off
st_on       bis.b   #STAT_LED,&P2OUT
            ret
st_off      bic.b   #STAT_LED,&P2OUT
            ret

;-------------------------------------------------------------------------------
; lowest_bit: R12.b (not 0) -> R12 = index of its lowest set bit (0..7)
;-------------------------------------------------------------------------------
lowest_bit  mov.b   R12,R13
            clr.w   R12
lb_loop     clrc
            rrc.b   R13                     ; lowest bit -> carry
            jc      lb_ret
            inc.w   R12
            jmp     lb_loop
lb_ret      ret

;-------------------------------------------------------------------------------
; bit_tab: note index -> LED / key mask
;-------------------------------------------------------------------------------
bit_tab     .byte   001h, 002h, 004h, 008h, 010h, 020h, 040h, 080h
            .end
