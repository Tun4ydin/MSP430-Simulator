;===============================================================================
; record.asm - recording and playback
; CENG 329 Eight-key musical instrument (MSP430G2553, pure assembly)
;
; Recording format: one 16-bit word per event in rec_buf (RAM)
;     bit 15..12  code      0..7 = note KEY1..KEY8, 8 = rest
;     bit 11..0   duration  in ticks of 1.024 ms (1..4095, max 4.19 s)
; A segment longer than 4095 ticks is stored as several events with the same
; code; playback joins them again. Two presses of the same key are always
; separated by a rest event (a key must be released, then debounced, before
; it can be pressed again), so repeated notes stay separate.
; The silence before the first note and after the last note is not stored.
;===============================================================================
            .cdecls C,LIST,"msp430.h"
            .include "defs.inc"

            .bss    rec_buf, REC_MAX*2, 2   ; the recording
            .bss    rec_count, 2, 2         ; events stored
            .bss    seg_ticks, 2, 2         ; length of the open segment
            .bss    pb_idx, 2, 2            ; next event to play
            .bss    pb_left, 2, 2           ; ticks left in the current event
            .bss    seg_code, 1             ; open segment: note, rest or none
            .bss    pb_code, 1              ; code being played
            .bss    pb_wait, 1              ; 1: wait for the start beep

            .text

;-------------------------------------------------------------------------------
; rec_begin: start a new, empty recording (the old one is replaced)
;-------------------------------------------------------------------------------
rec_begin   clr.w   &rec_count
            clr.w   &seg_ticks
            mov.b   #CODE_NONE,&seg_code    ; nothing until the first note
            ret

;-------------------------------------------------------------------------------
; rec_switch: R12 = code of the segment that starts now (note or CODE_REST).
; Stores the segment that just ended. May end the recording if memory fills.
;-------------------------------------------------------------------------------
rec_switch  push.w  R12
            call    #rec_emit
            pop.w   R12
            mov.b   R12,&seg_code
            clr.w   &seg_ticks
            ret

;-------------------------------------------------------------------------------
; rec_tick: once per tick in Record mode: time the open segment
;-------------------------------------------------------------------------------
rec_tick    cmp.w   #MODE_REC,&mode         ; may have left Record this tick
            jne     rt_ret
            cmp.b   #CODE_NONE,&seg_code
            jeq     rt_ret                  ; still waiting for the first note
            inc.w   &seg_ticks
            cmp.w   #SEG_MAX,&seg_ticks
            jlo     rt_ret
            call    #rec_emit               ; 4.19 s reached: store a part
            clr.w   &seg_ticks              ; and keep timing the same code
rt_ret      ret

;-------------------------------------------------------------------------------
; rec_emit: store (seg_code, seg_ticks) as one event
;   Nothing is stored before the first note or for a zero-length segment.
;   When the buffer becomes full the recording stops (rec_full).
;-------------------------------------------------------------------------------
rec_emit    cmp.b   #CODE_NONE,&seg_code
            jeq     re_ret
            mov.w   &seg_ticks,R13
            tst.w   R13
            jz      re_ret
            mov.w   &rec_count,R14
            cmp.w   #REC_MAX,R14
            jhs     rec_full
            mov.b   &seg_code,R15           ; R15 = code << 12
            swpb    R15
            rla.w   R15
            rla.w   R15
            rla.w   R15
            rla.w   R15
            bis.w   R13,R15                 ;     | duration
            rla.w   R14
            mov.w   R15,rec_buf(R14)
            inc.w   &rec_count
            cmp.w   #REC_MAX,&rec_count
            jhs     rec_full
re_ret      ret

;-------------------------------------------------------------------------------
; rec_full: storage is full. Keep what was recorded, warn, go to Free Play.
;   Warning: 3 short high beeps on buzzer B and 3 flashes of the status LED.
;-------------------------------------------------------------------------------
rec_full    call    #rec_trim
            mov.b   #CODE_NONE,&seg_code
            mov.w   #767,&stat_ovr
            mov.w   #SEQ_FULL,R12
            br      #enter_free

;-------------------------------------------------------------------------------
; rec_stop: REC pressed while recording
;   A note that is still held is stored up to this moment; a rest in
;   progress is dropped.
;-------------------------------------------------------------------------------
rec_stop    cmp.b   #CODE_REST,&seg_code
            jeq     rs_end
            call    #rec_emit
            cmp.w   #MODE_REC,&mode
            jne     rs_ret                  ; memory filled while storing it
rs_end      call    #rec_trim
            mov.b   #CODE_NONE,&seg_code
            mov.w   #SEQ_REC_OFF,R12
            br      #enter_free
rs_ret      ret

; rec_trim: remove rest events from the end of the recording
rec_trim    mov.w   &rec_count,R14
            tst.w   R14
            jz      tr_ret
            rla.w   R14
            mov.w   rec_buf-2(R14),R13      ; last event
            and.w   #0F000h,R13
            cmp.w   #CODE_REST*1000h,R13
            jne     tr_ret
            dec.w   &rec_count
            jmp     rec_trim
tr_ret      ret

;-------------------------------------------------------------------------------
; pb_begin: prepare playback (it starts after the start beep has finished)
;-------------------------------------------------------------------------------
pb_begin    clr.w   &pb_idx
            clr.w   &pb_left
            mov.b   #CODE_NONE,&pb_code
            mov.b   #1,&pb_wait
            ret

;-------------------------------------------------------------------------------
; pb_task: once per tick in Playback mode
;   An event of D ticks is loaded at tick t and the next one at tick t + D,
;   so every note and rest lasts exactly as long as it was recorded.
;-------------------------------------------------------------------------------
pb_task     tst.b   &pb_wait
            jz      pb_run
            tst.w   &bp_ptr                 ; start beep still running?
            jnz     pb_ret
            clr.b   &pb_wait
            jmp     pb_next                 ; load the first event now

pb_run      dec.w   &pb_left
            jnz     pb_ret

pb_next     mov.w   &pb_idx,R14
            cmp.w   &rec_count,R14
            jhs     pb_end
            inc.w   &pb_idx
            rla.w   R14
            mov.w   rec_buf(R14),R12
            mov.w   R12,R13
            and.w   #0FFFh,R13
            mov.w   R13,&pb_left            ; duration
            and.w   #0F000h,R12             ; code -> R12 = 0..8
            swpb    R12
            rra.w   R12
            rra.w   R12
            rra.w   R12
            rra.w   R12
            cmp.b   R12,&pb_code
            jeq     pb_ret                  ; continuation of a long segment
            mov.b   R12,&pb_code
            cmp.b   #CODE_REST,R12
            jeq     pb_rest
            call    #note_on                ; note: both buzzers + its LED
            mov.b   bit_tab(R12),R12
            br      #led_write
pb_rest     call    #note_off               ; rest: silence, LEDs off
            clr.b   R12
            br      #led_write

pb_end      mov.w   #SEQ_FREE,R12           ; melody over: back to Free Play
            br      #enter_free
pb_ret      ret
            .end
