;===============================================================================
; main.asm - reset, initialisation, main loop, mode control, WDT tick ISR
; CENG 329 Eight-key musical instrument (MSP430G2553, pure assembly)
;
; Program structure
;   RESET      : clock, ports, timers, RAM, WDT tick -> main_loop
;   main_loop  : sleeps in LPM0; runs tick_task once for every elapsed tick
;   WDT_ISR    : every 1.024 ms: count the tick, debounce all keys, wake CPU
;   tick_task  : beep sequencer -> function keys -> current mode -> status LED
;===============================================================================
            .cdecls C,LIST,"msp430.h"
            .include "defs.inc"
            .def    RESET

;-------------------------------------------------------------------------------
; RAM variables (.bss is cleared by RESET, see "clear RAM")
;-------------------------------------------------------------------------------
            .bss    tick, 2, 2          ; free-running tick counter
            .bss    tick_pend, 2, 2     ; ticks not yet processed by main
            .bss    mode, 2, 2          ; MODE_FREE / REC / PLAY / GAME
            .bss    play_hold, 2, 2     ; how long PLAY has been held (ticks)
            .bss    stat_ovr, 2, 2      ; >0: status LED shows a warning flash

            .bss    db1_raw, 1          ; note keys: last raw sample
            .bss    db1_cnt, 1          ;            ticks the sample is stable
            .bss    keys, 1             ;            debounced state, 1 = down
            .bss    key_down, 1         ;            press edges (ISR -> main)
            .bss    key_up, 1           ;            release edges
            .bss    db2_raw, 1          ; REC/PLAY: same five variables
            .bss    db2_cnt, 1
            .bss    fn_keys, 1
            .bss    fn_down, 1
            .bss    fn_up, 1
            .bss    ev_kdown, 1         ; edge snapshot used during one tick
            .bss    ev_kup, 1
            .bss    ev_fdown, 1
            .bss    ev_fup, 1
            .bss    key_lock, 1         ; 1: ignore notes until all keys up
            .bss    active_note, 1      ; sounding note 0..7 or CODE_NONE
            .bss    play_armed, 1       ; PLAY pressed in Free Play, not yet
                                        ; released (short) or held (long)

;-------------------------------------------------------------------------------
            .text
            .retain
            .retainrefs
;-------------------------------------------------------------------------------
RESET       mov.w   #__STACK_END,SP         ; stack at the top of RAM
            mov.w   #WDTPW|WDTHOLD,&WDTCTL  ; stop the watchdog

; clear RAM (no C start-up code runs, so .bss is not zeroed for us)
            mov.w   #0200h,R15
ClearRAM    clr.w   0(R15)
            incd.w  R15
            cmp.w   #0400h,R15
            jlo     ClearRAM

; clock: DCO 8 MHz from the factory calibration, MCLK = SMCLK = DCO
            cmp.b   #0FFh,&CALBC1_8MHZ      ; calibration erased?
            jeq     $                       ; then stop here (never expected)
            clr.b   &DCOCTL
            mov.b   &CALBC1_8MHZ,&BCSCTL1
            mov.b   &CALDCO_8MHZ,&DCOCTL
            mov.b   #LFXT1S_2,&BCSCTL3      ; ACLK = VLO: no crystal on P2.6/7

; port 1: eight note keys, inputs with pull-ups (pressed = 0)
            clr.b   &P1DIR
            clr.b   &P1SEL
            clr.b   &P1SEL2
            mov.b   #0FFh,&P1OUT            ; pull-up (not pull-down)
            mov.b   #0FFh,&P1REN
            clr.b   &P1IE

; port 2: 595 lines, buzzers, REC/PLAY keys, status LED
            mov.b   #FN_REC|FN_PLAY,&P2OUT  ; pull-ups on the two keys
            mov.b   #FN_REC|FN_PLAY,&P2REN
            mov.b   #SR_SER|BUZ_A|SR_SRCLK|SR_RCLK|BUZ_B|STAT_LED,&P2DIR
            mov.b   #BUZ_A|BUZ_B,&P2SEL     ; P2.1 = TA1.1, P2.6 = TA0.1,
            clr.b   &P2SEL2                 ; P2.7 = GPIO (P2SEL.7 = 0)
            clr.b   &P2IE

; peripherals and variables
            call    #snd_init               ; both timers stopped, pins low
            mov.b   #CODE_NONE,&active_note
            mov.b   #1,&key_lock            ; a key held at power-up is ignored
            mov.w   #MODE_FREE,&mode        ; start in Free Play
            mov.b   #0FFh,&led_cur
            clr.b   R12
            call    #led_write              ; all note LEDs off
            mov.w   #SEQ_FREE,R12
            call    #beep_start             ; short "ready" beep on buzzer B

; 1.024 ms tick: WDT interval mode, SMCLK / 8192
            mov.w   #WDT_MDLY_8,&WDTCTL
            bis.b   #WDTIE,&IE1

;-------------------------------------------------------------------------------
; main_loop: run one tick_task per elapsed tick, sleep in LPM0 otherwise.
; GIE and CPUOFF are set by the same instruction, so a tick that arrives
; after the check cannot be lost.
;-------------------------------------------------------------------------------
main_loop   dint
            nop
            tst.w   &tick_pend
            jnz     ml_run
            bis.w   #LPM0|GIE,SR            ; sleep until WDT_ISR
            nop
            jmp     main_loop
ml_run      eint
            dec.w   &tick_pend
            call    #tick_task
            jmp     main_loop

;-------------------------------------------------------------------------------
; tick_task: everything that happens once per tick
;-------------------------------------------------------------------------------
tick_task   dint                            ; take the edges seen by the ISR
            nop
            mov.b   &key_down,&ev_kdown
            mov.b   &key_up,&ev_kup
            mov.b   &fn_down,&ev_fdown
            mov.b   &fn_up,&ev_fup
            clr.b   &key_down
            clr.b   &key_up
            clr.b   &fn_down
            clr.b   &fn_up
            eint

            call    #beep_tick              ; buzzer B sound effects
            call    #fn_task                ; REC / PLAY -> mode changes
            mov.w   &mode,R12
            call    mode_tab(R12)           ; work of the current mode
            call    #status_task            ; status LED
            ret

mode_tab    .word   keys_task               ; MODE_FREE
            .word   rec_task                ; MODE_REC
            .word   pb_task                 ; MODE_PLAY
            .word   game_task               ; MODE_GAME

rec_task    call    #keys_task              ; play exactly as in Free Play
            call    #rec_tick               ; and time the current segment
            ret

;-------------------------------------------------------------------------------
; fn_task: REC and PLAY keys
;   REC  : Free -> Record, Record -> Free (keeps the melody),
;          Playback/Game -> Free (abort)
;   PLAY : Free: short press (released < 1 s) -> Playback,
;                held 1 s -> Game
;          Record: ignored.  Playback/Game: -> Free (abort)
;-------------------------------------------------------------------------------
fn_task     bit.b   #FN_REC,&ev_fdown
            jz      ft_play
            mov.w   &mode,R12
            br      fn_rec_tab(R12)
fn_rec_tab  .word   fr_free, fr_rec, fr_abort, fr_abort

fr_free     clr.b   &play_armed
            br      #enter_rec
fr_rec      br      #rec_stop
fr_abort    clr.b   &play_armed
            mov.w   #SEQ_FREE,R12
            br      #enter_free

ft_play     bit.b   #FN_PLAY,&ev_fdown
            jz      ft_hold
            cmp.w   #MODE_FREE,&mode
            jeq     ft_arm
            cmp.w   #MODE_REC,&mode
            jeq     ft_ret                  ; ignored while recording
            jmp     fr_abort                ; stop playback or game
ft_arm      mov.b   #1,&play_armed
            clr.w   &play_hold
            ret

ft_hold     tst.b   &play_armed
            jz      ft_ret
            cmp.w   #MODE_FREE,&mode
            jne     ft_disarm
            bit.b   #FN_PLAY,&ev_fup
            jnz     ft_short
            inc.w   &play_hold
            cmp.w   #LONG_PRESS,&play_hold
            jlo     ft_ret
            clr.b   &play_armed             ; held long enough: game
            br      #game_begin
ft_short    clr.b   &play_armed             ; released early: playback
            br      #enter_play
ft_disarm   clr.b   &play_armed
ft_ret      ret

;-------------------------------------------------------------------------------
; Mode entry routines. Every one of them stops the sound, clears the LEDs and
; sets key_lock, so a mode change can never start or record a note.
;-------------------------------------------------------------------------------
; enter_free: R12 = beep sequence to play (0 = none)
enter_free  push.w  R12
            call    #note_off
            clr.b   R12
            call    #led_write
            mov.w   #MODE_FREE,&mode
            mov.b   #1,&key_lock
            mov.b   #CODE_NONE,&active_note
            pop.w   R12
            tst.w   R12
            jz      ef_ret
            call    #beep_start
ef_ret      ret

enter_rec   call    #note_off
            clr.b   R12
            call    #led_write
            mov.b   #1,&key_lock
            mov.b   #CODE_NONE,&active_note
            call    #rec_begin              ; empty buffer: replaces the old one
            mov.w   #MODE_REC,&mode
            mov.w   #SEQ_REC_ON,R12
            br      #beep_start

enter_play  tst.w   &rec_count
            jnz     ep_go
            mov.w   #511,&stat_ovr          ; nothing recorded: 2 flashes,
            mov.w   #SEQ_EMPTY,R12          ; 2 low beeps, stay in Free Play
            br      #beep_start
ep_go       call    #note_off
            clr.b   R12
            call    #led_write
            mov.b   #1,&key_lock
            mov.b   #CODE_NONE,&active_note
            call    #pb_begin
            mov.w   #MODE_PLAY,&mode
            mov.w   #SEQ_PLAY_ON,R12
            br      #beep_start

;-------------------------------------------------------------------------------
; keys_task: monophonic keyboard for Free Play and Record
;   - key_lock: nothing sounds until every note key has been released
;   - a new press always wins ("last note priority"); if several keys go
;     down in the same tick the lowest note wins
;   - releasing the sounding key stops it; a key that is still held from
;     before is not restarted, so no note appears that was not pressed
;-------------------------------------------------------------------------------
keys_task   tst.b   &key_lock
            jz      kt_free
            tst.b   &keys                   ; still a key down?
            jnz     kt_ret
            clr.b   &key_lock               ; all released: unlock
            ret

kt_free     mov.b   &ev_kdown,R12
            tst.b   R12
            jz      kt_rel
            call    #lowest_bit             ; R12 = note index 0..7
            br      #start_note

kt_rel      cmp.b   #CODE_NONE,&active_note
            jeq     kt_ret
            mov.b   &active_note,R12
            mov.b   bit_tab(R12),R13
            bit.b   R13,&keys               ; sounding key still down?
            jnz     kt_ret
            br      #stop_note
kt_ret      ret

; start_note: R12 = note 0..7
start_note  cmp.w   #MODE_REC,&mode
            jne     sn_go
            push.w  R12
            call    #rec_switch             ; close the last segment, open note
            pop.w   R12
            cmp.w   #MODE_REC,&mode         ; memory full -> already in Free
            jne     sn_ret
sn_go       mov.b   R12,&active_note
            call    #note_on                ; keeps R12
            mov.b   bit_tab(R12),R12
            call    #led_write              ; only the matching LED
sn_ret      ret

stop_note   cmp.w   #MODE_REC,&mode
            jne     sp_go
            mov.w   #CODE_REST,R12
            call    #rec_switch             ; close the note, open a rest
sp_go       mov.b   #CODE_NONE,&active_note
            call    #note_off
            clr.b   R12
            br      #led_write

;-------------------------------------------------------------------------------
; WDT_ISR: 1.024 ms tick
;   Each key group is sampled once per tick. A new sample value restarts the
;   stability counter; after DEBOUNCE_TICKS equal samples the value becomes
;   the debounced state and the changed bits are added to the edge flags.
;-------------------------------------------------------------------------------
WDT_ISR     push.w  R12
            push.w  R13
            push.w  R14
            inc.w   &tick
            inc.w   &tick_pend

; note keys on P1 (inverted so that 1 = pressed)
            mov.b   &P1IN,R12
            inv.b   R12
            cmp.b   R12,&db1_raw
            jeq     k1_same
            mov.b   R12,&db1_raw            ; changed: start counting again
            clr.b   &db1_cnt
            jmp     k2
k1_same     cmp.b   #DEBOUNCE_TICKS,&db1_cnt
            jhs     k2                      ; already accepted
            inc.b   &db1_cnt
            cmp.b   #DEBOUNCE_TICKS,&db1_cnt
            jne     k2
            mov.b   &keys,R13               ; stable now: accept it
            xor.b   R12,R13                 ; R13 = bits that changed
            mov.b   R13,R14
            and.b   R12,R14                 ; changed and now down = pressed
            bis.b   R14,&key_down
            bic.b   R12,R13                 ; changed and now up = released
            bis.b   R13,&key_up
            mov.b   R12,&keys

; REC and PLAY on P2.4 / P2.5
k2          mov.b   &P2IN,R12
            inv.b   R12
            and.b   #FN_REC|FN_PLAY,R12
            cmp.b   R12,&db2_raw
            jeq     k2_same
            mov.b   R12,&db2_raw
            clr.b   &db2_cnt
            jmp     isr_end
k2_same     cmp.b   #DEBOUNCE_TICKS,&db2_cnt
            jhs     isr_end
            inc.b   &db2_cnt
            cmp.b   #DEBOUNCE_TICKS,&db2_cnt
            jne     isr_end
            mov.b   &fn_keys,R13
            xor.b   R12,R13
            mov.b   R13,R14
            and.b   R12,R14
            bis.b   R14,&fn_down
            bic.b   R12,R13
            bis.b   R13,&fn_up
            mov.b   R12,&fn_keys

isr_end     pop.w   R14
            pop.w   R13
            pop.w   R12
            bic.w   #LPM0,0(SP)             ; wake main_loop on return
            reti

;-------------------------------------------------------------------------------
; Stack and interrupt vectors
;-------------------------------------------------------------------------------
            .global __STACK_END
            .sect   .stack

            .sect   ".int10"                ; WDT interval timer
            .short  WDT_ISR
            .sect   ".reset"                ; power-up / reset
            .short  RESET
            .end
