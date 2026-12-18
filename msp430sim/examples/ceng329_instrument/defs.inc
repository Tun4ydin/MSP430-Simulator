;===============================================================================
; defs.inc - shared constants and symbols
; CENG 329 Eight-key musical instrument (MSP430G2553, pure assembly)
;
; Register convention used in every file:
;   R12-R15  scratch: any subroutine may change them (arguments in R12, R13)
;   R4-R11   not used
;   The WDT ISR saves and restores every register it touches.
;===============================================================================

;------------------------------------------------------------------------------
; Timing (1 tick = 8192 / 8 MHz = 1.024 ms, from the WDT interval timer)
;------------------------------------------------------------------------------
DEBOUNCE_TICKS  .set    8               ; input must be stable 8 ticks (~8 ms)
LONG_PRESS      .set    977             ; PLAY held >= 1.0 s -> game
SEG_MAX         .set    4095            ; longest duration of one stored event

;------------------------------------------------------------------------------
; Recording
;------------------------------------------------------------------------------
REC_MAX         .set    192             ; events in the RAM buffer (384 bytes)
                                        ; set to 10 for the "storage full" test
CODE_REST       .set    8               ; event code for a rest (notes are 0..7)
CODE_NONE       .set    0FFh            ; "no segment / no note"

;------------------------------------------------------------------------------
; Modes (even numbers: they index a word jump table)
;------------------------------------------------------------------------------
MODE_FREE       .set    0
MODE_REC        .set    2
MODE_PLAY       .set    4
MODE_GAME       .set    6

;------------------------------------------------------------------------------
; Pins
;   P1.0..P1.7  KEY1..KEY8 (active low, internal pull-ups)
;------------------------------------------------------------------------------
SR_SER          .set    BIT0            ; P2.0 -> 74HC595 SER   (pin 14)
BUZ_A           .set    BIT1            ; P2.1 -> TA1.1 -> buzzer A driver
SR_SRCLK        .set    BIT2            ; P2.2 -> 74HC595 SRCLK (pin 11)
SR_RCLK         .set    BIT3            ; P2.3 -> 74HC595 RCLK  (pin 12)
FN_REC          .set    BIT4            ; P2.4 <- REC key  (active low)
FN_PLAY         .set    BIT5            ; P2.5 <- PLAY key (active low)
BUZ_B           .set    BIT6            ; P2.6 -> TA0.1 -> buzzer B driver
STAT_LED        .set    BIT7            ; P2.7 -> mode status LED

;------------------------------------------------------------------------------
; Shared variables (defined in main.asm)
;------------------------------------------------------------------------------
                .global tick, tick_pend, mode
                .global keys, fn_keys, key_lock, active_note
                .global ev_kdown, ev_kup, ev_fdown, ev_fup
                .global led_cur, stat_ovr
                .global rec_buf, rec_count, seg_code, seg_ticks
                .global pb_idx, pb_left, pb_code, pb_wait
                .global bp_ptr, bp_left, snd_note
                .global gm_state, gm_timer, gm_cue, gm_count, gm_score
                .global gm_window, gm_frame, gm_beeps, gm_idle, lfsr

;------------------------------------------------------------------------------
; Shared subroutines and tables
;------------------------------------------------------------------------------
                .global enter_free, enter_rec, enter_play
                .global led_write, led_force, status_task, bit_tab
                .global keys_task, lowest_bit
                .global snd_init, note_on, note_off, beep_start, beep_tick
                .global SEQ_REC_ON, SEQ_REC_OFF, SEQ_PLAY_ON, SEQ_FREE
                .global SEQ_EMPTY, SEQ_FULL, SEQ_READY, SEQ_MISS, SEQ_POINT
                .global rec_begin, rec_tick, rec_stop, rec_switch
                .global pb_begin, pb_task
                .global game_begin, game_task
