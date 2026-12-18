;===============================================================================
; game.asm - bonus: Follow the Lights
; CENG 329 Eight-key musical instrument (MSP430G2553, pure assembly)
;
; Round: 16 cues. Each cue lights one random LED; the player must press the
; matching key while it is lit. The response window starts at 1.0 s and
; shrinks by 25 ms per cue (625 ms for the last cue).
;   hit     : the key goes down (a new press edge) during the window and no
;             other key goes down with it -> +1 point, the note sounds
;   miss    : a wrong key, or no press before the window ends (timeout)
;             -> miss animation on all 8 LEDs + low buzz on buzzer B
; Only press edges count, so a key held across cues never scores again.
; End: the score (0..16) is shown in binary on the LEDs (LED1 = bit 0) and
; buzzer B beeps once per point. REC or PLAY, or 15 s, return to Free Play.
;===============================================================================
            .cdecls C,LIST,"msp430.h"
            .include "defs.inc"

ROUND_CUES  .set    16
WINDOW_0    .set    977                     ; 1000 ms
WINDOW_STEP .set    24                      ;   25 ms
GAP_TICKS   .set    391                     ;  400 ms dark between cues
HIT_TICKS   .set    146                     ;  150 ms note after a hit
FRAME_TICKS .set    73                      ;   75 ms per animation frame
SCORE_PAUSE .set    488                     ;  500 ms before the first beep
BEEP_GAP    .set    244                     ;  250 ms between score beeps
SCORE_SHOW  .set    14648                   ;   15 s, then back to Free Play

GS_READY    .set    0                       ; game states (word jump table)
GS_GAP      .set    2
GS_CUE      .set    4
GS_HIT      .set    6
GS_MISS     .set    8
GS_SCORE    .set    10

            .bss    gm_state, 2, 2
            .bss    gm_timer, 2, 2
            .bss    gm_window, 2, 2
            .bss    gm_idle, 2, 2
            .bss    lfsr, 2, 2
            .bss    gm_cue, 1               ; cued note 0..7
            .bss    gm_count, 1             ; cues shown so far
            .bss    gm_score, 1
            .bss    gm_frame, 1             ; miss animation frame
            .bss    gm_beeps, 1             ; score beeps still to play

            .text

;-------------------------------------------------------------------------------
; game_begin: entered from Free Play by holding PLAY for 1 s
;-------------------------------------------------------------------------------
game_begin  call    #note_off
            clr.b   R12
            call    #led_write
            mov.b   #CODE_NONE,&active_note
            mov.w   #MODE_GAME,&mode
            clr.b   &gm_score
            clr.b   &gm_count
            mov.w   #WINDOW_0,&gm_window
            mov.w   &tick,R12               ; seed: time since power-up
            bis.w   #1,R12                  ; an LFSR must not start at 0
            mov.w   R12,&lfsr
            mov.w   #GS_READY,&gm_state
            mov.w   #SEQ_READY,R12          ; beep - beep - BEEP
            br      #beep_start

;-------------------------------------------------------------------------------
; game_task: once per tick in Game mode
;-------------------------------------------------------------------------------
game_task   mov.w   &gm_state,R12
            br      gs_tab(R12)
gs_tab      .word   gs_ready, gs_gap, gs_cue, gs_hit, gs_miss, gs_score

gs_ready    tst.w   &bp_ptr                 ; wait for the "ready" beeps
            jnz     gm_ret
to_gap      mov.w   #GAP_TICKS,&gm_timer
            mov.w   #GS_GAP,&gm_state
gm_ret      ret

; dark pause, then the next cue (or the score after the last one)
gs_gap      dec.w   &gm_timer
            jnz     gm_ret
            cmp.b   #ROUND_CUES,&gm_count
            jhs     to_score
            call    #rand8
            mov.b   R12,&gm_cue
            mov.b   bit_tab(R12),R12
            call    #led_write              ; one LED = the cue
            mov.w   &gm_window,&gm_timer
            sub.w   #WINDOW_STEP,&gm_window
            inc.b   &gm_count
            mov.w   #GS_CUE,&gm_state
            ret

; waiting for the player
gs_cue      mov.b   &ev_kdown,R13           ; new presses this tick
            tst.b   R13
            jz      gc_wait
            mov.b   &gm_cue,R12
            cmp.b   bit_tab(R12),R13        ; exactly the cued key?
            jne     to_miss
            inc.b   &gm_score               ; hit
            call    #note_on                ; R12 = cue
            mov.w   #HIT_TICKS,&gm_timer
            mov.w   #GS_HIT,&gm_state
            ret
gc_wait     dec.w   &gm_timer
            jnz     gm_ret                  ; window still open
                                            ; else: timeout = miss
to_miss     clr.b   &gm_frame
            mov.b   &miss_tab,R12
            call    #led_write
            mov.w   #FRAME_TICKS,&gm_timer
            mov.w   #GS_MISS,&gm_state
            mov.w   #SEQ_MISS,R12
            br      #beep_start

; the note of a hit sounds for HIT_TICKS
gs_hit      dec.w   &gm_timer
            jnz     gm_ret
            call    #note_off
            clr.b   R12
            call    #led_write
            jmp     to_gap

; miss animation: 8 frames
gs_miss     dec.w   &gm_timer
            jnz     gm_ret
            inc.b   &gm_frame
            cmp.b   #8,&gm_frame
            jhs     gm_mdone
            mov.b   &gm_frame,R12
            mov.b   miss_tab(R12),R12
            call    #led_write
            mov.w   #FRAME_TICKS,&gm_timer
            ret
gm_mdone    clr.b   R12
            call    #led_write
            jmp     to_gap

; end of round
to_score    mov.b   &gm_score,R12
            call    #led_write              ; score in binary
            mov.b   &gm_score,&gm_beeps
            mov.w   #SCORE_PAUSE,&gm_timer
            mov.w   #SCORE_SHOW,&gm_idle
            mov.w   #GS_SCORE,&gm_state
            tst.b   &gm_score
            jnz     gm_ret
            mov.w   #SEQ_EMPTY,R12          ; 0 points: two low beeps
            br      #beep_start

gs_score    dec.w   &gm_idle
            jz      gsc_exit
            tst.b   &gm_beeps
            jz      gm_ret
            dec.w   &gm_timer
            jnz     gm_ret
            dec.b   &gm_beeps               ; one beep per point
            mov.w   #BEEP_GAP,&gm_timer
            mov.w   #SEQ_POINT,R12
            br      #beep_start
gsc_exit    mov.w   #SEQ_FREE,R12
            br      #enter_free

;-------------------------------------------------------------------------------
; rand8: R12 = pseudo-random 0..7
;   16-bit Galois LFSR, taps 0B400h (x^16 + x^14 + x^13 + x^11 + 1),
;   stepped 3 times so that every cue gets 3 new bits.
;-------------------------------------------------------------------------------
rand8       mov.w   #3,R13
r8_step     clrc
            rrc.w   &lfsr                   ; output bit -> carry
            jnc     r8_next
            xor.w   #0B400h,&lfsr
r8_next     dec.w   R13
            jnz     r8_step
            mov.w   &lfsr,R12
            and.w   #7,R12
            ret

;-------------------------------------------------------------------------------
; miss animation: outside -> inside, then all LEDs blink twice
;-------------------------------------------------------------------------------
miss_tab    .byte   081h, 042h, 024h, 018h, 0FFh, 000h, 0FFh, 000h
            .end
