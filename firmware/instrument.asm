;*******************************************************************************
; CENG 329 - Eight-key musical instrument                         MSP430G2553
;
; 8 keys, 8 note LEDs, 2 passive buzzers, 3 mode LEDs and 3 control buttons on
; one controller. Modes: Free Play, Record, Playback and the bonus game Follow
; the Lights.
;
; MAIN   Every 5 ms TickIsr reads all keys and wakes the main loop. The main loop
;        debounces the keys, runs the active mode and updates sound and LEDs.
;
; KEYS   One bit per key: bit 0 = Do4, Re, Mi, Fa, Sol, La, Si, bit 7 = Do5.
;        Sound, LEDs and recording all come from such bits, so they stay in step.
;
; SOUND  Each buzzer has its own output of the Timer1_A hardware, which makes an
;        exact square wave without help from the main loop.
;          one key held    one buzzer plays the note, the other one plays the
;                          same note one octave higher: both are always heard
;          two keys held   each buzzer plays one of the two notes
;          songs           buzzer 1 plays the melody, buzzer 2 the bass
;
; PINS
;   P1.0 P1.1 P1.2 P2.3 P1.4 P1.5 P1.6 P1.7    note lines 0-7 (key n and LED n)
;   P2.5       line of the mode LED FREE  (green)
;   P2.6       line of the REC button and the mode LED REC   (red)
;   P2.7       line of the PLAY button and the mode LED PLAY (yellow)
;   P2.0       LEDCOM  common side of all LEDs     (low = LEDs can light)
;   P2.2       KEYCOM  common side of the 10 keys  (low = keys can be read)
;   P1.3       GAME button to GND (this is also S1 on the LaunchPad)
;   P2.1       TA1.1 -- 220 ohm -- buzzer 1 -- GND
;   P2.4       TA1.2 -- 220 ohm -- buzzer 2 -- GND
;
; ONE LINE
;   pin --+--|>|---- 1k -- LEDCOM     LED, long leg at the pin
;         +--[ key ]-- 1k -- KEYCOM   push button
;   There are 16 I/O pins for 11 buttons, 11 LEDs and 2 buzzers, so a key and its
;   LED share one pin. Normally the pin drives the LED (LEDCOM low, KEYCOM
;   disconnected). For about 50 us in every 5 ms the LEDs are off, the pins are
;   inputs with pull-ups and KEYCOM is low: a pressed key reads as 0. Every line
;   has only its own key, so no combination of keys can look like another key.
;
;   LaunchPad only (MSP-EXP430G2ET): remove J6 (LED on P1.0), J7 (LED on P1.6),
;   the 3 jumpers of J8 (RGB LED on P2.1, P2.3, P2.5) and the RXD and TXD
;   jumpers of J101 (P1.1, P1.2).
;
; CONTROLS
;   REC   Free Play -> Record, press again to stop
;   PLAY  Free Play -> Playback, press again to stop (in Record: stop and play)
;   GAME  Free Play -> Follow the Lights, press again to leave. The 8 keys
;         choose the song.
;   Extra: hold PLAY and press a key = built-in song of that key (they are listed
;   at SongList). PLAY stops the song.
;*******************************************************************************
            .cdecls C,LIST,"msp430g2553.h"
            .def    RESET

;------------------------------- pins ------------------------------------------
P1LINES     .equ    0F7h            ; note lines 0-2 and 4-7, same bits as P1
P2LINES     .equ    0E8h            ; note line 3 (P2.3), FREE, REC, PLAY
NOTE3       .equ    08h             ; note line 3 is bit 3 on port 2 as well
GAMEBTN     .equ    08h             ; P1.3
LEDCOM      .equ    01h             ; P2.0
KEYCOM      .equ    04h             ; P2.2, its output bit is always 0
BUZZERS     .equ    12h             ; P2.1, P2.4

TICK        .equ    5000            ; 5 ms at 1 MHz
LEADIN      .equ    100             ; 0.5 s of silence before playback starts

;------------------------------- modes and controls ----------------------------
M_FREE      .equ    0               ; also used as index into word tables
M_REC       .equ    2
M_PLAY      .equ    4
M_GAME      .equ    6
M_SONG      .equ    8
C_GAME      .equ    08h             ; bits of ctlPrev, ctlNew (P1.3)
C_REC       .equ    40h             ; (P2.6)
C_PLAY      .equ    80h             ; (P2.7)
C_ALL       .equ    0C8h

;------------------------------- recorder --------------------------------------
; One event = one word:  bit 15      1 = press, 0 = release
;                        bits 14-12  key number 0-7
;                        bits 11-0   ticks since the previous event
REC_MAX     .equ    180             ; events (360 bytes of RAM) = 90 notes
REC_LAST    .equ    175             ; new presses stop here: 5 places are kept
                                    ; so that every held note gets its release
T_MAX       .equ    4095            ; longest time in one event (20.5 s)

SONG_GAP    .equ    4               ; 20 ms between two notes of a song
HOLD1       .equ    003Fh           ; melody bits of a step all 1: keep ringing
HOLD2       .equ    0FC0h           ; the same for the second note

;------------------------------- game ------------------------------------------
G_PICK      .equ    0               ; states: the player chooses a song
G_PLAY      .equ    2               ; the song is running
G_ANIM      .equ    4               ; wrong key or too late: animation
G_SCORE     .equ    6               ; show the score
G_KEY       .equ    0040h           ; bit in a step: the player plays this note
G_START     .equ    200             ; 1 s from the choice to the first LED
G_AGAIN     .equ    60              ; 0.3 s from the animation to the next LED
G_LEAD      .equ    75              ; the LED lights 375 ms before its note
G_LATE      .equ    80              ; at most 400 ms too late is still a hit
G_ATTACK    .equ    3               ; 15 ms of silence before a note
G_END       .equ    200             ; 1 s after the song, then the score
ANIM_LEN    .equ    16              ; pictures in AnimTab
ANIM_T      .equ    14              ; 70 ms per picture

;------------------------------- variables (RAM) -------------------------------
            .bss    keyIn,6,2       ; keys:     debounced state, two counter words
            .bss    ctlIn,6,2       ; controls: debounced state, two counter words
            .bss    keysNow,2,2     ; debounced keys, 1 = held
            .bss    keysPrev,2,2    ; the same, one tick ago
            .bss    stale,2,2       ; keys held since a mode change: ignored
            .bss    notes,2,2       ; keys that are being played
            .bss    sndMask,2,2     ; keys to hear
            .bss    ledMask,2,2     ; keys to light
            .bss    voiceA,2,2      ; what buzzer 1 plays: bit 0-7 = that note,
            .bss    voiceB,2,2      ;   bit 8-15 = one octave higher, 0 = off
            .bss    ledOut,2,2      ; port picture for TickIsr: P1 low, P2 high
            .bss    recCount,2,2    ; number of stored events
            .bss    recPrev,2,2     ; notes as recorded so far
            .bss    recTime,2,2     ; ticks since the last event
            .bss    playIdx,2,2
            .bss    playWait,2,2
            .bss    gTimer,2,2      ; ticks until the next picture
            .bss    gBlink,2,2      ; blinks shown in the score
            .bss    gTarget,2,2     ; the cued key (one bit), 0 = none
            .bss    gNote,2,2       ; note number * 2 of the cued key
            .bss    gLen,2,2        ; length of that note
            .bss    gWindow,2,2     ; ticks left to press the key
            .bss    gHit,2,2        ; note number * 2 of the last hit
            .bss    gRing,2,2       ; ticks until both buzzers stop
            .bss    aUnit,2,2       ; the reader that runs ahead for the LEDs:
            .bss    aPart,2,2       ; the same four words as songUnit, songPart,
            .bss    aPtr,2,2        ; songPtr and songWait
            .bss    aWait,2,2
            .bss    mUnit,2,2       ; place in the song just after the cued note
            .bss    mPart,2,2
            .bss    mPtr,2,2
            .bss    songUnit,2,2    ; ticks per time unit
            .bss    songPart,2,2    ; next entry in the list of parts
            .bss    songPtr,2,2     ; next step
            .bss    songWait,2,2    ; ticks left in this step
            .bss    recBuf,360,2    ; REC_MAX words
            .bss    ticks,1         ; ticks waiting to be processed
            .bss    mode,1
            .bss    rawKeys,1       ; written by TickIsr, 0 = pressed
            .bss    rawCtl,1        ; written by TickIsr, 0 = pressed
            .bss    ctlPrev,1
            .bss    ctlNew,1        ; controls pressed in this tick
            .bss    recFull,1
            .bss    warn,1          ; "nothing recorded" blink timer
            .bss    blink,1         ; free running counter for blinking
            .bss    gState,1
            .bss    gScore,1
            .bss    gStep,1
            .bss    gDelay,1        ; ticks until the note of a hit starts
            .bss    gPer,1          ; points per LED in the score
; R4 and R5 belong to ToneIsr: half period of buzzer 1 and buzzer 2.

;*******************************************************************************
            .text
            .retain
            .retainrefs

RESET:      mov.w   #__STACK_END,SP
            mov.w   #WDTPW|WDTHOLD,&WDTCTL

            clr.b   &DCOCTL                     ; 1 MHz calibrated DCO
            mov.b   &CALBC1_1MHZ,&BCSCTL1
            mov.b   &CALDCO_1MHZ,&DCOCTL
            mov.b   #LFXT1S_2,&BCSCTL3          ; no crystal on P2.6/P2.7

            mov.w   #0200h,R12                  ; clear all RAM except the stack
ClrRam:     clr.w   0(R12)
            incd.w  R12
            cmp.w   #03F0h,R12
            jlo     ClrRam

            ; --- ports: LEDs off, KEYCOM disconnected, GAME with pull-up
            mov.b   #GAMEBTN,&P1OUT
            mov.b   #P1LINES,&P1DIR
            mov.b   #P1LINES|GAMEBTN,&P1REN     ; pull-ups work while reading
            mov.b   #LEDCOM,&P2OUT
            mov.b   #BUZZERS,&P2SEL             ; timer outputs; P2.6, P2.7 GPIO
            clr.b   &P2SEL2
            mov.b   #P2LINES,&P2REN
            mov.b   #P2LINES|LEDCOM|BUZZERS,&P2DIR

            ; --- debounce counters start at 3
            mov.w   #0FFFFh,&keyIn+2
            mov.w   #0FFFFh,&keyIn+4
            mov.w   #0FFFFh,&ctlIn+2
            mov.w   #0FFFFh,&ctlIn+4

            ; --- Timer1: runs freely at 1 MHz, makes the two notes
            mov.w   #TASSEL_2|MC_2|TACLR,&TA1CTL
            ; --- Timer0: one tick every 5 ms
            mov.w   #TICK-1,&TA0CCR0
            mov.w   #CCIE,&TA0CCTL0
            mov.w   #TASSEL_2|MC_1|TACLR,&TA0CTL

;------------------------------- main loop -------------------------------------
MainLoop:   dint
            nop
            tst.b   &ticks
            jnz     Work
            bis.w   #GIE|CPUOFF,SR              ; sleep until the next tick
            nop
            jmp     MainLoop

Work:       dec.b   &ticks                      ; a late tick is never lost
            eint
            nop
            inc.b   &blink

            mov.b   &rawKeys,R12                ; the 8 keys
            xor.b   #0FFh,R12                   ; pressed = 1
            mov.w   #keyIn,R15
            call    #Debounce
            mov.w   &keyIn,&keysNow

            mov.b   &rawCtl,R12                 ; the 3 buttons
            xor.b   #C_ALL,R12                  ; pressed = 1
            mov.w   #ctlIn,R15
            call    #Debounce
            mov.b   &ctlIn,R12                  ; which were pressed just now?
            mov.b   R12,R13
            bic.b   &ctlPrev,R13
            mov.b   R12,&ctlPrev
            mov.b   R13,&ctlNew
            tst.b   R13
            jz      RunMode
            call    #Controls

RunMode:    call    #CheckSong
            mov.b   &mode,R12
            call    ModeJump(R12)               ; run the active mode

            cmp.b   #M_GAME,&mode               ; game and songs set the buzzers
            jhs     Show                        ; themselves
            call    #SoundUpdate
Show:       call    #ShowLeds
            mov.w   &keysNow,&keysPrev
            jmp     MainLoop

ModeJump:   .word   FreeTick, RecTick, PlayTick, GameTick, SongTick

;*******************************************************************************
; INPUTS
;*******************************************************************************
; Debounce: an input changes only after 4 equal samples in a row (20 ms).
;   Every input has its own 2-bit counter; one bit is kept in 2(R15), one in
;   4(R15), so all inputs are counted at the same time.
;   in: R12 = raw state, R15 = address of keyIn or ctlIn (3 words)
;   out: the first word is the debounced state
;-------------------------------------------------------------------------------
Debounce:   xor.w   0(R15),R12                  ; 1 = differs from the state
            and.w   R12,2(R15)                  ; no difference: counter = 3
            inv.w   2(R15)                      ; difference: count down
            and.w   R12,4(R15)
            xor.w   2(R15),4(R15)
            and.w   2(R15),R12                  ; counter wrapped to 3: accept
            and.w   4(R15),R12
            xor.w   R12,0(R15)
            ret

;*******************************************************************************
; MODES
;*******************************************************************************
; Controls: act on the buttons in ctlNew.
;-------------------------------------------------------------------------------
Controls:   mov.b   &mode,R13
            bit.b   #C_GAME,&ctlNew
            jz      CoRec
            cmp.b   #M_FREE,R13
            jeq     GameStart
            cmp.b   #M_GAME,R13
            jeq     GoFree
CoRec:      bit.b   #C_REC,&ctlNew
            jz      CoPlay
            cmp.b   #M_FREE,R13
            jeq     RecStart
            cmp.b   #M_REC,R13
            jeq     RecStop
CoPlay:     bit.b   #C_PLAY,&ctlNew
            jz      CoRet
            cmp.b   #M_FREE,R13
            jeq     PlayStart
            cmp.b   #M_PLAY,R13
            jeq     GoFree
            cmp.b   #M_SONG,R13
            jeq     GoFree
            cmp.b   #M_REC,R13
            jne     CoRet
            call    #RecStop
            jmp     PlayStart
CoRet:      ret

;-------------------------------------------------------------------------------
; GoFree / EnterMode (R12 = new mode)
;   All notes stop. Keys that are held right now are ignored until they are
;   released, so changing the mode can never add a note.
;-------------------------------------------------------------------------------
GoFree:     mov.w   #M_FREE,R12
EnterMode:  mov.b   R12,&mode
            mov.w   &keysNow,&stale
            clr.w   &notes
            clr.w   &sndMask
            clr.w   &ledMask
            clr.b   &warn
            clr.w   &voiceA
            clr.w   &voiceB
Quiet:      clr.w   &TA1CCTL1                   ; both buzzers off, pins low
            clr.w   &TA1CCTL2
            ret

;------------------------------- Free Play -------------------------------------
FreeTick:   call    #AcceptKeys
ShowNotes:  mov.w   &notes,&sndMask             ; hear and light what is played
            mov.w   &notes,&ledMask
            ret

;-------------------------------------------------------------------------------
; AcceptKeys: notes = held keys that may sound.
;   At most two notes at once; a third key waits until one of the two is
;   released.
;-------------------------------------------------------------------------------
AcceptKeys: mov.w   &keysNow,R12
            and.w   R12,&stale                  ; released: valid again
            bic.w   &stale,R12
            and.w   R12,&notes                  ; stop released keys
            mov.w   R12,R13
            bic.w   &notes,R13                  ; R13 = keys asking to start
            tst.w   R13                         ; (BIC does not set the flags)
            jz      AkRet
AkLoop:     mov.w   R13,R14
            inv.w   R14
            inc.w   R14
            and.w   R13,R14                     ; R14 = lowest of them
            bic.w   R14,R13
            mov.w   &notes,R15
            bis.w   R14,R15                     ; R15 = notes with this key
            mov.w   R15,R12
            mov.w   R12,R14                     ; x AND (x-1) removes one bit
            dec.w   R14
            and.w   R14,R12
            mov.w   R12,R14
            dec.w   R14
            and.w   R14,R12
            jnz     AkNext                      ; three notes: not now
            mov.w   R15,&notes
AkNext:     tst.w   R13
            jnz     AkLoop
AkRet:      ret

;------------------------------- Record ----------------------------------------
RecStart:   mov.w   #M_REC,R12
            call    #EnterMode
            clr.w   &recCount                   ; replace the old recording
            clr.w   &recPrev
            clr.w   &recTime
            clr.b   &recFull
            ret

RecStop:    clr.w   &notes                      ; notes still held end here
            call    #RecNotes
            jmp     GoFree

RecTick:    call    #AcceptKeys
            call    #RecNotes
            jmp     ShowNotes

;-------------------------------------------------------------------------------
; RecNotes: store every difference between notes and recPrev as an event.
;   The clock starts with the first note, later rests are kept exactly.
;-------------------------------------------------------------------------------
RecNotes:   tst.w   &recCount
            jz      RnDiff
            inc.w   &recTime
            cmp.w   #T_MAX,&recTime
            jlo     RnDiff
            cmp.w   #REC_LAST,&recCount         ; 20.5 s without an event:
            jhs     RnHold
            clr.w   R14                         ; repeat the state of key 0,
            bit.w   #1,&recPrev                 ; this only carries the time
            jz      RnWait
            bis.w   #8000h,R14
RnWait:     call    #RecPut
            jmp     RnDiff
RnHold:     mov.b   #1,&recFull
            mov.w   #T_MAX,&recTime

RnDiff:     mov.w   &notes,R12
            xor.w   &recPrev,R12                ; R12 = keys that changed
            tst.b   &recFull
            jz      RnHave
            and.w   &recPrev,R12                ; full: store releases only
RnHave:     tst.w   R12
            jz      RnRet
            mov.w   #1,R13                      ; R13 = bit of the key
            clr.w   R14                         ; R14 = event being built
RnLoop:     bit.w   R13,R12
            jz      RnNext
            bit.w   R13,&notes
            jz      RnPut
            cmp.w   #REC_LAST,&recCount
            jhs     RnFull
            bis.w   #8000h,R14                  ; it is a press
RnPut:      xor.w   R13,&recPrev
            call    #RecPut
            bic.w   #8000h,R14
            jmp     RnNext
RnFull:     mov.b   #1,&recFull                 ; keep playing, stop storing
RnNext:     add.w   #1000h,R14                  ; next key number
            rla.b   R13
            jnz     RnLoop
RnRet:      ret

; RecPut: append event R14 with the time since the previous one.  uses R15
RecPut:     cmp.w   #REC_MAX,&recCount
            jhs     RpRet
            mov.w   &recCount,R15
            rla.w   R15
            mov.w   R14,recBuf(R15)
            add.w   &recTime,recBuf(R15)
            inc.w   &recCount
            clr.w   &recTime
RpRet:      ret

;------------------------------- Playback --------------------------------------
PlayStart:  tst.w   &recCount
            jnz     PsGo
            mov.b   #120,&warn                  ; empty: blink PLAY for 0.6 s
            ret                                 ; and stay in Free Play
PsGo:       mov.w   #M_PLAY,R12
            call    #EnterMode
            clr.w   &playIdx
            mov.w   #LEADIN,&playWait
            ret

PlayTick:   dec.w   &playWait
            jnz     ShowNotes
PtNext:     mov.w   &playIdx,R15                ; play one event
            rla.w   R15
            mov.w   recBuf(R15),R12
            mov.w   R12,R13
            and.w   #7000h,R13
            swpb    R13
            rra.w   R13
            rra.w   R13
            rra.w   R13                         ; R13 = key number * 2
            mov.w   KeyBit(R13),R13
            tst.w   R12
            jn      PtOn
            bic.w   R13,&notes
            jmp     PtAdv
PtOn:       bis.w   R13,&notes
PtAdv:      inc.w   &playIdx
            cmp.w   &recCount,&playIdx
            jhs     PtEnd
            mov.w   &playIdx,R15                ; time until the next event
            rla.w   R15
            mov.w   recBuf(R15),R12
            and.w   #T_MAX,R12
            mov.w   R12,&playWait
            jz      PtNext                      ; same moment: play it now
            jmp     ShowNotes
PtEnd:      jmp     GoFree

;------------------------------- Songs -----------------------------------------
; Built-in songs, an extra. They do not touch the recording.
;   Hold PLAY and press one of the 8 keys: SongList has one song for each key.
;   PLAY stops the song. At the end the instrument returns to Free Play.
;   The songs also use sharps and notes outside our octave, so they set the two
;   buzzers directly: buzzer 1 plays the melody, buzzer 2 the bass.
;-------------------------------------------------------------------------------
CheckSong:  bit.b   #C_PLAY,&ctlPrev            ; PLAY held down?
            jz      CsRet
            tst.b   &mode                       ; only from Free Play or Playback
            jz      CsKeys
            cmp.b   #M_PLAY,&mode
            jne     CsRet
CsKeys:     mov.w   &keysNow,R12
            bic.w   &keysPrev,R12               ; new presses only
            and.w   &SongKeys,R12               ; only keys that have a song
            jz      CsRet
            mov.w   #SongList,R14
CsFind:     clrc                                ; which key was pressed?
            rrc.w   R12
            jc      CsFound
            incd.w  R14
            jmp     CsFind
CsFound:    mov.w   @R14,R14
            jmp     SongStart
CsRet:      ret

SongStart:  mov.w   R14,&songPart               ; list of speeds and parts
            mov.w   #SongNone,&songPtr          ; nothing left of this part
            mov.w   #60,&songWait               ; 0.3 s of silence first
            mov.w   #M_SONG,R12
            jmp     EnterMode

SongTick:   dec.w   &songWait
            jz      SgNext
            cmp.w   #SONG_GAP,&songWait         ; short gap: repeated notes are heard
            jne     SgRet
            mov.w   &songPtr,R15                ; look at the next step: a buzzer
            mov.w   @R15,R12                    ; that must keep ringing gets no gap
            mov.w   R12,R13
            and.w   #HOLD1,R13
            cmp.w   #HOLD1,R13
            jeq     SgGap2
            clr.w   &TA1CCTL1                   ; buzzer 1 off
            clr.w   &ledMask
SgGap2:     and.w   #HOLD2,R12
            cmp.w   #HOLD2,R12
            jeq     SgRet
            clr.w   &TA1CCTL2                   ; buzzer 2 off
            ret
SgNext:     call    #NextStep
            tst.w   R12
            jz      SgEnd
            mov.w   R12,R13                     ; melody = buzzer 1
            and.w   #HOLD1,R13
            cmp.w   #HOLD1,R13
            jeq     SgSecond                    ; keep ringing
            rla.w   R13
            mov.w   SongLed(R13),&ledMask       ; the LEDs follow the melody
            tst.w   R13
            jz      SgSecond                    ; 0 = rest
            call    #Buzz1
SgSecond:   and.w   #HOLD2,R12                  ; second note = buzzer 2
            jz      SgRet
            cmp.w   #HOLD2,R12
            jeq     SgRet                       ; keep ringing
            rra.w   R12
            rra.w   R12
            rra.w   R12
            rra.w   R12
            rra.w   R12                         ; R12 = number * 2
            jmp     Buzz2
SgRet:      ret
SgEnd:      jmp     GoFree

;-------------------------------------------------------------------------------
; NextStep: get the next step of a song (also used by the game).
;   out: R12 = step, 0 = the song is over; songWait = its length in ticks
;-------------------------------------------------------------------------------
NextStep:   mov.w   &songPtr,R15
            mov.w   @R15+,R12
            tst.w   R12
            jnz     NsStep
            mov.w   &songPart,R14               ; this part is over: next part
NsList:     mov.w   @R14+,R15
            tst.w   R15
            jz      NsRet
            cmp.w   #0100h,R15                  ; a small number is not a part:
            jhs     NsOpen
            mov.w   R15,&songUnit               ; it is the new speed
            jmp     NsList
NsOpen:     mov.w   R14,&songPart
            mov.w   @R15+,R12
NsStep:     mov.w   R15,&songPtr
            mov.w   R12,R13
            swpb    R13
            rra.b   R13
            rra.b   R13
            rra.b   R13
            rra.b   R13
            and.w   #000Fh,R13                  ; R13 = length in units
            clr.w   &songWait
NsLen:      add.w   &songUnit,&songWait
            dec.w   R13
            jnz     NsLen
NsRet:      ret

; Buzz1, Buzz2: start a note on one buzzer.  in: note number * 2 in R13 / R12
Buzz1:      clr.w   &TA1CCTL1
            mov.w   SongHalf(R13),R4
            mov.w   &TA1R,R14
            add.w   R4,R14
            mov.w   R14,&TA1CCR1
            mov.w   #OUTMOD_4|CCIE,&TA1CCTL1
            ret
Buzz2:      clr.w   &TA1CCTL2
            mov.w   SongHalf(R12),R5
            mov.w   &TA1R,R14
            add.w   R5,R14
            mov.w   R14,&TA1CCR2
            mov.w   #OUTMOD_4|CCIE,&TA1CCTL2
            ret

;------------------------------- Bonus: Follow the Lights ----------------------
; Rhythm game: the player performs one of the built-in songs by following the
; LEDs. One of the 8 keys chooses the song, the same key as with PLAY.
;   GameList has a slower version of every song for the game. The player plays
;   the steps marked with G_KEY. The instrument plays the others by itself, on
;   buzzer 1 only: notes that have no key (sharps, notes outside our octave) and
;   notes that are too fast. A hit sounds like Free Play: the note of the key on
;   buzzer 1 and one octave higher on buzzer 2.
;   The song is read twice. One reader runs G_LEAD ticks ahead and lights the
;   LEDs, the other one plays the notes of the instrument at the right time. So
;   the player has time to react and still plays in rhythm. The key counts until
;   G_LATE ticks after its note, or until the next LED is due.
;   A hit is one point. A wrong key or no key in time is a miss: animation, then
;   the song goes on after the missed note. Only new presses count, so holding a
;   key earns nothing. Presses while no LED is lit are ignored.
;   The round ends with the song. A perfect round lights all 8 LEDs: every LED
;   is gPer points, the next LED blinks once for each point left over.
;   GAME returns to Free Play.
;-------------------------------------------------------------------------------
GameStart:  mov.w   #M_GAME,R12
            call    #EnterMode
            call    #GmClear
            clr.b   &gScore
            mov.w   &GameKeys,&ledMask          ; one LED for each song to choose
            mov.b   #G_PICK,&gState
            ret

GmClear:    clr.w   &ledMask                    ; no cue, no sound
            clr.w   &gTarget
            clr.b   &gDelay
            clr.w   &gRing
            br      #Quiet

GameTick:   call    #GmRing
            mov.w   &keysNow,R12
            bic.w   &keysPrev,R12               ; R12 = new presses only
            mov.b   &gState,R13
            br      GameJump(R13)

GameJump:   .word   GmPick, GmPlay, GmAnim, GmScore

; GmRing: start the note of a hit, stop the buzzers when a note is over.
GmRing:     tst.b   &gDelay
            jz      GrStop
            dec.b   &gDelay
            jnz     GrStop
            mov.w   &gHit,R13
            mov.w   R13,R12
            add.w   #24,R12                     ; 12 half steps = one octave
            call    #Buzz1
            call    #Buzz2
GrStop:     tst.w   &gRing
            jz      GmRet
            dec.w   &gRing
            jnz     GmRet
            br      #Quiet

GmPick:     and.w   &GameKeys,R12               ; only keys that have a song
            jz      GmRet
            mov.w   #GameList,R15
GpLoop:     clrc                                ; which key was pressed?
            rrc.w   R12
            jc      GpFound
            incd.w  R15
            jmp     GpLoop
GmRet:      ret
GpFound:    mov.w   @R15,R15
            mov.w   @R15+,R12
            mov.b   R12,&gPer
            mov.w   R15,&mPart                  ; both readers start here
            mov.w   #SongNone,&mPtr
            clr.w   &ledMask
            mov.w   #G_START,&aWait
GmGo:       mov.w   &mUnit,&songUnit            ; put both readers on the mark
            mov.w   &mPart,&songPart
            mov.w   &mPtr,&songPtr
            mov.w   &aWait,&songWait
            add.w   #G_LEAD,&songWait
            mov.w   &mUnit,&aUnit
            mov.w   &mPart,&aPart
            mov.w   &mPtr,&aPtr
            mov.b   #G_PLAY,&gState
            ret

; GmSwap: exchange the two readers, so that NextStep works for both.
GmSwap:     mov.w   &songUnit,R13
            mov.w   &aUnit,&songUnit
            mov.w   R13,&aUnit
            mov.w   &songPart,R13
            mov.w   &aPart,&songPart
            mov.w   R13,&aPart
            mov.w   &songPtr,R13
            mov.w   &aPtr,&songPtr
            mov.w   R13,&aPtr
            mov.w   &songWait,R13
            mov.w   &aWait,&songWait
            mov.w   R13,&aWait
            ret

GmPlay:     tst.w   &gTarget
            jz      GmAhead                     ; nothing to press now
            tst.w   R12
            jz      GmLate
            cmp.w   R12,&gTarget
            jne     GmMiss                      ; wrong key
            inc.b   &gScore                     ; hit: one point
            clr.w   &gTarget
            clr.w   &ledMask
            call    #Quiet                      ; short silence, so that a
            mov.b   #G_ATTACK,&gDelay           ; repeated note is heard again
            mov.w   &gNote,&gHit
            mov.w   &gLen,&gRing
            sub.w   #SONG_GAP,&gRing
            jmp     GmAhead
GmLate:     dec.w   &gWindow
            jz      GmMiss                      ; too late

GmAhead:    tst.w   &aWait                      ; the reader for the LEDs
            jz      GmNow                       ; (0 = it has reached the end)
            dec.w   &aWait
            jnz     GmNow
            call    #GmSwap
            call    #NextStep
            call    #GmSwap
            bit.w   #G_KEY,R12
            jz      GmNow                       ; not for the player
            tst.w   &gTarget                    ; one LED at a time: the old cue
            jnz     GmMiss                      ; is too late now
            and.w   #HOLD1,R12
            rla.w   R12
            mov.w   R12,&gNote
            mov.w   SongLed(R12),&gTarget
            mov.w   &gTarget,&ledMask
            mov.w   &aWait,&gLen
            mov.w   #G_LEAD+G_LATE,&gWindow
            mov.w   &aUnit,&mUnit               ; after a miss go on from here
            mov.w   &aPart,&mPart
            mov.w   &aPtr,&mPtr

GmNow:      dec.w   &songWait                   ; the reader for the sound
            jnz     GmRet2
            call    #NextStep
            tst.w   R12
            jz      GmOver
            bit.w   #G_KEY,R12
            jnz     GmRet2                      ; the player plays it
            and.w   #HOLD1,R12
            jz      GmRet2                      ; rest
            tst.b   &gDelay
            jnz     GmRet2                      ; a hit in this moment goes first
            mov.w   R12,R13
            rla.w   R13
            call    #Quiet
            call    #Buzz1
            mov.w   &songWait,&gRing
            sub.w   #SONG_GAP,&gRing
GmRet2:     ret
GmOver:     tst.w   &gTarget
            jz      GmToScore
            mov.w   #1,&songWait                ; the last key is still open
            ret

GmMiss:     call    #GmClear
            mov.w   #32,R13                     ; Do and Re together: "wrong"
            call    #Buzz1
            mov.w   #36,R12
            call    #Buzz2
            clr.b   &gStep
            mov.w   #1,&gTimer
            mov.b   #G_ANIM,&gState
            ret

GmAnim:     dec.w   &gTimer
            jnz     GmRet
            mov.b   &gStep,R13
            cmp.b   #ANIM_LEN,R13
            jhs     GmGoOn
            rla.w   R13
            mov.w   AnimTab(R13),&ledMask
            mov.w   #ANIM_T,&gTimer
            inc.b   &gStep
            cmp.b   #8,&gStep
            jne     GmRet
            br      #Quiet                      ; the second half is silent
GmGoOn:     clr.w   &ledMask
            mov.w   #G_AGAIN,&aWait
            jmp     GmGo                        ; go on after the missed note

GmToScore:  clr.b   &gStep                      ; the last note may ring out
            clr.w   &gBlink
            clr.w   &gTarget                    ; from here: LEDs that stay lit
            mov.w   #G_END,&gTimer
            mov.b   #G_SCORE,&gState
            ret

GmScore:    dec.w   &gTimer
            jnz     GmRet
            mov.b   &gScore,R13                 ; divide the score by gPer:
            mov.b   &gPer,R12
            clr.w   R14                         ; R14 = full LEDs,
GmDiv:      cmp.w   R12,R13                     ; R13 = points left over
            jlo     GmDivEnd
            sub.w   R12,R13
            inc.w   R14
            jmp     GmDiv
GmDivEnd:   cmp.b   R14,&gStep
            jhs     GmRest
            setc                                ; one more LED
            rlc.w   &gTarget
            mov.w   &gTarget,&ledMask
            inc.b   &gStep
            mov.w   #30,&gTimer
            ret
GmRest:     tst.w   R13
            jz      GmRest2
            mov.w   &gTarget,R14
            bit.w   #1,&gBlink                   ; on, off, on, off ...
            jnz     GmBlink
            setc
            rlc.w   R14
GmBlink:    mov.w   R14,&ledMask
            mov.w   #50,&gTimer
            inc.w   &gBlink
            rla.w   R13
            cmp.w   R13,&gBlink
            jlo     GmRest2
            clr.w   &gBlink                      ; all blinks shown: long pause
            mov.w   #250,&gTimer
GmRest2:    ret

;*******************************************************************************
; OUTPUTS
;*******************************************************************************
; SoundUpdate: decide what the two buzzers play for the keys in sndMask.
;   A buzzer keeps its note until that key disappears, so starting or stopping
;   one note never interrupts the other one. A buzzer without a key of its own
;   plays the note of the other buzzer one octave higher.
;-------------------------------------------------------------------------------
SoundUpdate:
            mov.w   &sndMask,R12                ; R12 = wanted notes (0, 1 or 2)
            mov.w   &voiceA,R13
            and.w   R12,R13                     ; R13 = buzzer 1 keeps this note
            mov.w   &voiceB,R14
            and.w   R12,R14                     ; R14 = buzzer 2 keeps this note
            bic.w   R13,R12
            bic.w   R14,R12                     ; R12 = notes without a buzzer
SuNew:      tst.w   R12
            jz      SuFill
            mov.w   R12,R15
            inv.w   R15
            inc.w   R15
            and.w   R12,R15                     ; R15 = lowest of them
            bic.w   R15,R12
            tst.w   R13
            jnz     SuTryB
            mov.w   R15,R13                     ; buzzer 1 is free
            jmp     SuNew
SuTryB:     tst.w   R14
            jnz     SuFill
            mov.w   R15,R14                     ; buzzer 2 is free
            jmp     SuNew

SuFill:     tst.w   R13                         ; a free buzzer plays the octave:
            jnz     SuFillB                     ; same bit, upper byte
            mov.w   R14,R13
            swpb    R13
            jmp     SuSetA
SuFillB:    tst.w   R14
            jnz     SuSetA
            mov.w   R13,R14
            swpb    R14

SuSetA:     cmp.w   R13,&voiceA                 ; no change: do not touch it
            jeq     SuSetB
            mov.w   R13,&voiceA
            clr.w   &TA1CCTL1                   ; pin low, interrupt off
            tst.w   R13
            jz      SuSetB
            call    #HalfOf
            mov.w   R15,R4
            add.w   &TA1R,R15
            mov.w   R15,&TA1CCR1
            mov.w   #OUTMOD_4|CCIE,&TA1CCTL1    ; toggle the pin at each match
SuSetB:     cmp.w   R14,&voiceB
            jeq     SuRet
            mov.w   R14,&voiceB
            clr.w   &TA1CCTL2
            tst.w   R14
            jz      SuRet
            mov.w   R14,R13
            call    #HalfOf
            mov.w   R15,R5
            add.w   &TA1R,R15
            mov.w   R15,&TA1CCR2
            mov.w   #OUTMOD_4|CCIE,&TA1CCTL2
SuRet:      ret

; HalfOf: R13 = one bit (not 0), returns R15 = half period from HalfTab
HalfOf:     mov.w   #HalfTab,R15
HoNext:     clrc
            rrc.w   R13
            jc      HoFound
            incd.w  R15
            jmp     HoNext
HoFound:    mov.w   @R15,R15
            ret

;-------------------------------------------------------------------------------
; ShowLeds: make the port picture for TickIsr from the 8 note LEDs and the mode
;   LEDs (FREE, REC, PLAY; all three together = game).
;-------------------------------------------------------------------------------
ShowLeds:   mov.b   &mode,R13
            mov.w   ModeLeds(R13),R14           ; R14 = mode LEDs, P2 bits
            cmp.b   #M_REC,R13
            jne     SlWarn
            tst.b   &recFull                    ; memory full: REC blinks
            jz      SlSet
            bit.b   #20h,&blink
            jz      SlSet
            clr.w   R14
            jmp     SlSet
SlWarn:     tst.b   &warn                       ; nothing recorded: PLAY blinks
            jz      SlSet
            dec.b   &warn
            bit.b   #10h,&blink
            jz      SlSet
            bis.w   #C_PLAY,R14
SlSet:      mov.w   &ledMask,R12
            mov.w   R12,R13
            and.w   #NOTE3,R13                  ; note 3 is on port 2
            bis.w   R13,R14
            and.w   #P1LINES,R12
            bis.w   #GAMEBTN,R12                ; keep the pull-up of GAME
            swpb    R14
            bis.w   R14,R12
            mov.w   R12,&ledOut                 ; one move: never half finished
            ret

;*******************************************************************************
; INTERRUPTS
;*******************************************************************************
; ToneIsr: the timer has just toggled a buzzer pin by itself; we only set the
;   time of the next toggle. Delays in the software cannot bend the pitch.
ToneIsr:    add.w   &TA1IV,PC
            reti                                ; 0: nothing
            jmp     ToneA                       ; 2: CCR1
            jmp     ToneB                       ; 4: CCR2
            reti
            reti
            reti
ToneA:      add.w   R4,&TA1CCR1
            reti
ToneB:      add.w   R5,&TA1CCR2
            reti

; TickIsr (TA0 CCR0, every 5 ms): read all keys, then light the LEDs again. Only
;   this routine moves the lines and the two commons, so LEDs and keys can never
;   disturb each other.
TickIsr:    push.w  R12
            push.w  R13
            bis.b   #LEDCOM,&P2OUT              ; LEDs off
            mov.b   #P1LINES|GAMEBTN,&P1OUT     ; charge all lines high
            bis.b   #P2LINES,&P2OUT
            bic.b   #P1LINES,&P1DIR             ; let go: pull-ups hold them high
            bic.b   #P2LINES,&P2DIR
            bis.b   #KEYCOM,&P2DIR              ; KEYCOM low: pressed keys pull
            nop                                 ; their line down
            nop
            nop
            mov.b   &P1IN,R12
            mov.b   &P2IN,R13
            bic.b   #KEYCOM,&P2DIR              ; KEYCOM disconnected again

            push.w  R12                         ; sort the bits, 0 = pressed
            push.w  R13
            and.b   #P1LINES,R12
            and.b   #NOTE3,R13
            bis.b   R13,R12
            mov.b   R12,&rawKeys                ; the 8 keys
            pop.w   R13
            pop.w   R12
            and.b   #C_GAME,R12
            and.b   #C_REC|C_PLAY,R13
            bis.b   R13,R12
            mov.b   R12,&rawCtl                 ; the 3 buttons

            mov.w   &ledOut,R12                 ; the lines drive the LEDs again
            mov.b   R12,&P1OUT
            bis.b   #P1LINES,&P1DIR
            swpb    R12
            mov.b   R12,&P2OUT                  ; this also makes LEDCOM low
            bis.b   #P2LINES,&P2DIR
            inc.b   &ticks
            bic.w   #CPUOFF,4(SP)               ; SR is under the 2 saved registers
            pop.w   R13
            pop.w   R12
            reti

;*******************************************************************************
; CONSTANT TABLES
;*******************************************************************************
; Half period in microseconds = 500000 / frequency
HalfTab:    .word   1911            ; key 0  Do4     261.63 Hz
            .word   1703            ; key 1  Re4     293.66 Hz
            .word   1517            ; key 2  Mi4     329.63 Hz
            .word   1432            ; key 3  Fa4     349.23 Hz
            .word   1276            ; key 4  Sol4     392.00 Hz
            .word   1136            ; key 5  La4     440.00 Hz
            .word   1012            ; key 6  Si4     493.88 Hz
            .word   956             ; key 7  Do5     523.25 Hz
            .word   956             ; octave Do5     523.25 Hz
            .word   851             ; octave Re5     587.33 Hz
            .word   758             ; octave Mi5     659.26 Hz
            .word   716             ; octave Fa5     698.46 Hz
            .word   638             ; octave Sol5     783.99 Hz
            .word   568             ; octave La5     880.00 Hz
            .word   506             ; octave Si5     987.77 Hz
            .word   478             ; octave Do6    1046.50 Hz

KeyBit:     .word   0001h, 0002h, 0004h, 0008h, 0010h, 0020h, 0040h, 0080h

; Mode LEDs for M_FREE, M_REC, M_PLAY, M_GAME, M_SONG (bits of port 2)
ModeLeds:   .word   20h, 40h, 80h, 0E0h, 80h

; Miss animation on all 8 LEDs: lights run from both ends to the middle, the row
; fills up from the middle, then everything flashes. A cue is always one LED.
AnimTab:    .word   81h, 42h, 24h, 18h, 3Ch, 7Eh, 0FFh, 0FFh
            .word   00h, 00h, 0FFh, 0FFh, 00h, 00h, 0FFh, 0FFh

SongNone:   .word   0                       ; an empty part, used by SongStart

;>>> SONGS -----------------------------------------------------------------
; Written by song_tool: choose other songs there, changes made here get lost.
; A song is a list of parts, 0 = end. A number below 256 in the list sets the
; speed from there on, in ticks per unit. One step = one word:
;   bits 15-12  length in units
;   bits 11-6   second note = bass (0 = none)
;   bits 5-0    melody note (0 = rest)
; Note 63 = the last note of that buzzer keeps ringing (not in the first step
; of a part). Notes are numbered in half steps: 1 = La2 (110 Hz) ... 42 = Re6.
; Game: the first word is the number of points per LED in the score, the rest is
; a list like above. +40h (G_KEY) = the player plays this note.
; KEY 0 Do = Super Mario  (Koji Kondo)
; KEY 1 Re = Megalovania  (Toby Fox)
; KEY 2 Mi = Never Gonna Give You Up  (Rick Astley (Stock, Aitken, Waterman))
; KEY 3 Fa = Bad Apple!!  (ZUN (Touhou))
; KEY 4 Sol = Rush E  (Sheet Music Boss)
; KEY 5 La = Gut genug  (KitschKrieg, Blumengarten, Shirin David)
; KEY 6 Si = Lacrimosa  (Mozart, Requiem)
; KEY 7 high Do = The Real Slim Shady [r5MR7 INQwg]
SongKeys:   .word   00FFh                       ; keys that have a song with PLAY
SongList:   .word   Song0, Song1, Song2, Song3, Song4, Song5, Song6, Song7
GameKeys:   .word   00FFh                       ; keys that have a song in the game
GameList:   .word   Game0, Game1, Game2, Game3, Game4, Game5, Game6, Game7
Song0:      .word   10, Song0A, Song0B, Song0B, Song0C, 0
Song0A:     .word   03720h, 06720h, 06720h, 035DCh, 06720h, 066E3h, 06000h, 062D7h
            .word   06000h, 0
Song0B:     .word   0651Ch, 03000h, 06417h, 03000h, 062D4h, 03000h, 06419h, 0649Bh
            .word   0345Ah, 06419h, 04417h, 045E0h, 046E3h, 06725h, 03661h, 036E3h
            .word   03000h, 065E0h, 0351Ch, 0355Eh, 0649Bh, 03000h, 0
Song0C:     .word   0951Ch, 0
Game0:      .word   4, 19, Game0A, 0
Game0A:     .word   03054h, 06014h, 06054h, 03010h, 06054h, 06057h, 06000h, 06057h
            .word   06000h, 03054h, 06014h, 06054h, 03010h, 06054h, 06057h, 06000h
            .word   06057h, 06000h, 0605Ch, 03000h, 06057h, 03000h, 06054h, 03000h
            .word   06059h, 0605Bh, 0301Ah, 06059h, 04057h, 04014h, 04017h, 06059h
            .word   03055h, 03017h, 03000h, 06054h, 0301Ch, 0301Eh, 0605Bh, 03000h
            .word   0605Ch, 03000h, 06057h, 03000h, 06054h, 03000h, 06059h, 0605Bh
            .word   0301Ah, 06059h, 04057h, 04014h, 04017h, 06059h, 03015h, 03017h
            .word   03000h, 06054h, 0301Ch, 0301Eh, 0605Bh, 03000h, 0905Ch, 0
Song1:      .word   25, Song1A, Song1B, 0
Song1A:     .word   01012h, 01012h, 0201Eh, 03019h, 02018h, 02017h, 02015h, 01012h
            .word   01015h, 01017h, 01010h, 01010h, 0201Eh, 03019h, 02018h, 02017h
            .word   02015h, 01012h, 01015h, 01017h, 0100Fh, 0100Fh, 0201Eh, 03019h
            .word   02018h, 02017h, 02015h, 01012h, 01015h, 01017h, 0100Eh, 0100Eh
            .word   0201Eh, 03019h, 02018h, 02017h, 02015h, 01012h, 01015h, 01017h
            .word   0
Song1B:     .word   01192h, 01192h, 0219Eh, 03199h, 02198h, 02197h, 02195h, 01192h
            .word   01195h, 01197h, 01110h, 01110h, 0211Eh, 03119h, 02118h, 02117h
            .word   02115h, 01112h, 01115h, 01117h, 010CFh, 010CFh, 020DEh, 030D9h
            .word   020D8h, 020D7h, 020D5h, 010D2h, 010D5h, 010D7h, 0108Eh, 0108Eh
            .word   0209Eh, 03099h, 02098h, 02097h, 02095h, 01092h, 01095h, 01097h
            .word   0
Game1:      .word   4, 40, Game1A, 0
Game1A:     .word   01052h, 01012h, 0201Eh, 03059h, 02018h, 02057h, 02015h, 01052h
            .word   01015h, 01017h, 01050h, 01010h, 0201Eh, 03059h, 02018h, 02057h
            .word   02015h, 01052h, 01015h, 01017h, 0100Fh, 0100Fh, 0201Eh, 03059h
            .word   02018h, 02057h, 02015h, 01052h, 01015h, 01017h, 0100Eh, 0100Eh
            .word   0201Eh, 03059h, 02018h, 02057h, 02015h, 01052h, 01015h, 01017h
            .word   01052h, 01012h, 0201Eh, 03059h, 02018h, 02057h, 02015h, 01052h
            .word   01015h, 01017h, 01050h, 01010h, 0201Eh, 03059h, 02018h, 02057h
            .word   02015h, 01052h, 01015h, 01017h, 0100Fh, 0100Fh, 0201Eh, 03059h
            .word   02018h, 02057h, 02015h, 01052h, 01015h, 01017h, 0100Eh, 0100Eh
            .word   0201Eh, 03059h, 02018h, 02057h, 02015h, 01052h, 01015h, 01017h
            .word   01052h, 01012h, 0201Eh, 03059h, 02018h, 02057h, 02015h, 01012h
            .word   01015h, 01017h, 08052h, 0
Song2:      .word   27, Song2A, Song2B, 0
Song2A:     .word   01010h, 01012h, 01015h, 01012h, 03099h, 03099h, 06117h, 01110h
            .word   01112h, 01115h, 01112h, 03057h, 03057h, 03195h, 01194h, 02192h
            .word   01190h, 01192h, 01195h, 01192h, 04095h, 02097h, 03114h, 01112h
            .word   04110h, 02110h, 0
Song2B:     .word   04057h, 08195h, 01190h, 01192h, 01195h, 01192h, 03099h, 03099h
            .word   06117h, 01110h, 01112h, 01115h, 01112h, 0405Ch, 02054h, 03195h
            .word   01194h, 02192h, 01190h, 01192h, 01195h, 01192h, 04095h, 02097h
            .word   03114h, 01112h, 04110h, 02110h, 04117h, 08255h, 0
Game2:      .word   3, 37, Game2A, 0
Game2A:     .word   01050h, 01012h, 01015h, 01012h, 03059h, 03059h, 06057h, 01050h
            .word   01012h, 01015h, 01012h, 03057h, 03017h, 03015h, 01014h, 02012h
            .word   01050h, 01012h, 01015h, 01012h, 04055h, 02057h, 03014h, 01012h
            .word   04050h, 02010h, 04057h, 08055h, 01050h, 01012h, 01015h, 01012h
            .word   03059h, 03019h, 06057h, 01050h, 01012h, 01015h, 01012h, 0405Ch
            .word   02054h, 03015h, 01014h, 02012h, 01050h, 01012h, 01015h, 01012h
            .word   04055h, 02057h, 03014h, 01012h, 04050h, 02010h, 04057h, 08055h
            .word   0
Song3:      .word   43, Song3A, Song3B, Song3A, Song3C, Song3D, 0
Song3A:     .word   01192h, 01194h, 01195h, 01197h, 02199h, 0119Eh, 0119Ch, 02199h
            .word   02192h, 01199h, 01197h, 01195h, 01194h, 01092h, 01094h, 01095h
            .word   01097h, 02099h, 01097h, 01095h, 0
Song3B:     .word   01054h, 01052h, 01054h, 01055h, 01054h, 01052h, 01051h, 01054h
            .word   0
Song3C:     .word   02054h, 02055h, 02057h, 02059h, 0
Song3D:     .word   0109Ch, 0109Eh, 01099h, 01097h, 02099h, 01097h, 01099h, 0111Ch
            .word   0111Eh, 01119h, 01117h, 02119h, 01117h, 01119h, 01197h, 01195h
            .word   01194h, 01190h, 02192h, 01190h, 01192h, 01194h, 01195h, 01197h
            .word   01199h, 04192h, 0
Game3:      .word   4, 55, Game3A, 0
Game3A:     .word   01052h, 01014h, 01055h, 01017h, 02059h, 0101Eh, 0101Ch, 02059h
            .word   02052h, 01059h, 01017h, 01055h, 01014h, 01052h, 01014h, 01055h
            .word   01017h, 02059h, 01057h, 01015h, 01054h, 01012h, 01014h, 01015h
            .word   01054h, 01012h, 01011h, 01014h, 01052h, 01014h, 01015h, 01017h
            .word   02059h, 0101Eh, 0101Ch, 02059h, 02052h, 01059h, 01017h, 01015h
            .word   01014h, 01052h, 01014h, 01015h, 01017h, 02059h, 01017h, 01015h
            .word   02054h, 02055h, 02057h, 02059h, 0105Ch, 0101Eh, 01019h, 01017h
            .word   02059h, 01017h, 01019h, 0105Ch, 0101Eh, 01019h, 01017h, 02059h
            .word   01017h, 01019h, 01057h, 01015h, 01014h, 01010h, 02052h, 01010h
            .word   01012h, 01054h, 01015h, 01017h, 01019h, 04052h, 0
Song4:      .word   18, Song4A, 56, Song4B, Song4C, 44, Song4C, 36
            .word   Song4D, 30, Song4E, 26, Song4F, 23, Song4C, Song4C
            .word   21, Song4G, Song4H, Song4I, 0
Song4A:     .word   04014h, 0C000h, 02014h, 06000h, 02014h, 06000h, 02014h, 02000h
            .word   02014h, 02000h, 02014h, 02000h, 02014h, 02000h, 01014h, 01000h
            .word   01014h, 01000h, 01014h, 01000h, 01014h, 01000h, 01014h, 01000h
            .word   01014h, 01000h, 01014h, 01000h, 01014h, 01000h, 01214h, 01214h
            .word   01214h, 01214h, 01214h, 01214h, 01214h, 01214h, 01520h, 01520h
            .word   01520h, 01520h, 01520h, 01520h, 01520h, 01520h, 02000h, 0404Dh
            .word   02000h, 0
Song4B:     .word   02040h, 02400h, 02200h, 02400h, 0
Song4C:     .word   01054h, 01014h, 01414h, 01014h, 01214h, 01014h, 01414h, 01014h
            .word   0
Song4D:     .word   01054h, 01014h, 01414h, 01014h, 01214h, 01015h, 01414h, 01013h
            .word   01054h, 01000h, 01419h, 01000h, 0221Ch, 02400h, 0
Song4E:     .word   0131Eh, 0101Eh, 0149Eh, 0101Eh, 0121Eh, 0101Ch, 0149Bh, 0101Eh
            .word   0105Ch, 0101Ch, 0141Ch, 0101Ch, 0121Ch, 0101Bh, 01419h, 0101Ch
            .word   0
Song4F:     .word   010DBh, 0101Bh, 014DBh, 0101Bh, 01296h, 01000h, 014DBh, 01000h
            .word   04218h, 02200h, 02000h, 0
Song4G:     .word   01054h, 01015h, 01414h, 01013h, 01214h, 01000h, 01419h, 0101Ch
            .word   01060h, 01000h, 01425h, 01000h, 02228h, 02400h, 0
Song4H:     .word   011AAh, 01028h, 01367h, 0102Ah, 01128h, 01027h, 01365h, 01028h
            .word   010E7h, 01025h, 01324h, 01027h, 01065h, 01020h, 0141Ch, 01019h
            .word   0
Song4I:     .word   01221h, 01020h, 0129Eh, 0101Ch, 0131Bh, 01019h, 01218h, 0101Bh
            .word   08059h, 0
Game4:      .word   4, 56, Game4A, 44, Game4B, 38, Game4C, 28
            .word   Game4D, 0
Game4A:     .word   01054h, 01014h, 01054h, 01014h, 01054h, 01014h, 01054h, 01014h
            .word   01054h, 01014h, 01054h, 01014h, 01054h, 01014h, 01054h, 01014h
            .word   0
Game4B:     .word   01054h, 01014h, 01014h, 01014h, 01054h, 01015h, 01014h, 01013h
            .word   01054h, 01000h, 01019h, 01000h, 0205Ch, 02000h, 0
Game4C:     .word   0101Eh, 0101Eh, 0101Eh, 0101Eh, 0101Eh, 0105Ch, 0101Bh, 0101Eh
            .word   0105Ch, 0101Ch, 0101Ch, 0101Ch, 0105Ch, 0101Bh, 01019h, 0101Ch
            .word   0105Bh, 0101Bh, 0101Bh, 0105Bh, 01016h, 01000h, 0105Bh, 01000h
            .word   04018h, 02000h, 02000h, 0
Game4D:     .word   01054h, 01014h, 01014h, 01014h, 01054h, 01014h, 01014h, 01014h
            .word   01054h, 01014h, 01014h, 01014h, 01054h, 01014h, 01014h, 01014h
            .word   01054h, 01015h, 01014h, 01013h, 01054h, 01000h, 01019h, 0101Ch
            .word   01054h, 01000h, 01019h, 01000h, 0205Ch, 02000h, 0101Eh, 0101Ch
            .word   0101Bh, 0101Eh, 0105Ch, 0101Bh, 01019h, 0101Ch, 0105Bh, 01019h
            .word   01018h, 0101Bh, 01059h, 01014h, 0101Ch, 01019h, 01055h, 01014h
            .word   01012h, 0101Ch, 0105Bh, 01019h, 01018h, 0101Bh, 08059h, 0
Song5:      .word   25, Song5A, Song5B, Song5C, Song5D, Song5C, Song5E, 0
Song5A:     .word   0201Ch, 0201Bh, 0201Ch, 0101Bh, 0101Ch, 0213Fh, 02FDBh, 0213Fh
            .word   02FD9h, 0213Fh, 01FD7h, 0313Fh, 02112h, 041BFh, 041BFh, 0219Ch
            .word   01FDBh, 011BFh, 0235Ch, 01FDBh, 01FDCh, 0223Fh, 02FDBh, 0223Fh
            .word   02FD9h, 0223Fh, 01FDEh, 0323Fh, 02219h, 042FFh, 022FFh, 05FD7h
            .word   0
Song5B:     .word   025DEh, 015DEh, 025DEh, 0
Song5C:     .word   01100h, 02FD9h, 03219h, 03217h, 02217h, 025DEh, 015DEh, 025DEh
            .word   01180h, 02FD9h, 03299h, 03297h, 02297h, 0259Eh, 0159Eh, 0259Eh
            .word   01200h, 02FD9h, 032D9h, 032D7h, 022D7h, 025DEh, 015DEh, 025DEh
            .word   0
Song5D:     .word   012C0h, 02FD9h, 033D9h, 033D7h, 023D7h, 025DEh, 015DEh, 025DEh
            .word   0
Song5E:     .word   012C0h, 02FD9h, 033D9h, 033D7h, 0A2D7h, 0
Game5:      .word   4, 30, Game5A, 0
Game5A:     .word   0201Ah, 02059h, 0201Ah, 01019h, 0301Ah, 04059h, 04057h, 04055h
            .word   0A050h, 0201Ah, 02059h, 0201Ah, 01019h, 0301Ah, 04059h, 04057h
            .word   0405Ch, 08057h, 05055h, 0205Ch, 0101Ch, 0201Ch, 01000h, 02057h
            .word   03017h, 03055h, 02015h, 0205Ch, 0101Ch, 0201Ch, 01000h, 02057h
            .word   03017h, 03055h, 02015h, 0205Ch, 0101Ch, 0201Ch, 01000h, 02057h
            .word   03017h, 03055h, 02015h, 0205Ch, 0101Ch, 0201Ch, 01000h, 02057h
            .word   03017h, 03055h, 02015h, 0205Ch, 0101Ch, 0201Ch, 01000h, 02057h
            .word   03017h, 03055h, 02015h, 0205Ch, 0101Ch, 0201Ch, 01000h, 02057h
            .word   03017h, 03055h, 02015h, 0201Ch, 0101Ch, 0201Ch, 01000h, 02017h
            .word   03057h, 03015h, 02015h, 0201Ch, 0101Ch, 0201Ch, 01000h, 02017h
            .word   03057h, 03015h, 0A055h, 0
Song6:      .word   38, Song6A, Song6B, Song6B, Song6C, Song6D, 44, Song6E
            .word   0
Song6A:     .word   02480h, 02FDDh, 02FDEh, 02540h, 02FE5h, 02FE6h, 02500h, 02FDEh
            .word   02FDDh, 025C0h, 02FE8h, 02FE6h, 02540h, 02FE5h, 02FEAh, 022C0h
            .word   02FE6h, 02FE3h, 02240h, 02FE0h, 02FE1h, 02340h, 02FE5h, 02FDDh
            .word   0
Song6B:     .word   02199h, 0247Fh, 02480h, 02240h, 02361h, 0239Eh, 0221Eh, 024BFh
            .word   0247Fh, 0205Dh, 023BFh, 02340h, 0
Song6C:     .word   02192h, 021BFh, 02340h, 02054h, 0223Fh, 02340h, 02195h, 0227Fh
            .word   02180h, 02117h, 022FFh, 02100h, 02259h, 0237Fh, 02240h, 0221Bh
            .word   023FFh, 02200h, 0205Ch, 0243Fh, 02340h, 022DEh, 024BFh, 022C0h
            .word   0
Song6D:     .word   0211Fh, 0243Fh, 022FFh, 020A0h, 0243Fh, 022FFh, 02061h, 0243Fh
            .word   0227Fh, 02122h, 024FFh, 0237Fh, 020E3h, 024BFh, 022FFh, 020A4h
            .word   024BFh, 0233Fh, 02065h, 024BFh, 0237Fh, 0205Dh, 0247Fh, 0237Fh
            .word   0
Song6E:     .word   02159h, 0237Fh, 0223Fh, 0207Fh, 0235Ah, 022D9h, 02192h, 0237Fh
            .word   0227Fh, 081BFh, 0
Game6:      .word   2, 34, Game6A, 0
Game6A:     .word   04054h, 02000h, 02000h, 0205Ch, 02019h, 06059h, 04018h, 02000h
            .word   04054h, 02000h, 02000h, 0205Ch, 02019h, 06059h, 04018h, 02000h
            .word   0400Dh, 02000h, 0400Fh, 02000h, 04050h, 02000h, 04052h, 02000h
            .word   04054h, 02000h, 04016h, 02000h, 04057h, 02000h, 04059h, 02000h
            .word   0601Ah, 0605Bh, 0605Ch, 0601Dh, 0601Eh, 0601Fh, 06020h, 06018h
            .word   08054h, 02055h, 02014h, 0F059h, 0
Song7:      .word   5, Song7A, 0
Song7A:     .word   0B01Ch, 0701Fh, 04000h, 07023h, 06000h, 0A018h, 0A01Ch, 0F000h
            .word   0A000h, 09018h, 03000h, 06017h, 07017h, 04000h, 0C01Ah, 04000h
            .word   04018h, 0C000h, 04018h, 04017h, 05015h, 05000h, 05017h, 03017h
            .word   0F000h, 01000h, 0901Ch, 03000h, 0501Fh, 06000h, 0A017h, 02000h
            .word   07024h, 0F000h, 0D000h, 0501Bh, 06000h, 05018h, 06000h, 05017h
            .word   0F000h, 0E000h, 0C018h, 04017h, 04018h, 05017h, 05015h, 04000h
            .word   07017h, 0F000h, 04000h, 09013h, 06013h, 06000h, 09017h, 06011h
            .word   08000h, 0A010h, 0F000h, 08000h, 07018h, 06000h, 0E017h, 0F000h
            .word   0F000h, 02000h, 04017h, 03018h, 05017h, 07015h, 04000h, 08017h
            .word   05000h, 0501Fh, 0F000h, 03000h, 09013h, 08017h, 0F000h, 01000h
            .word   0601Ch, 0701Dh, 0F000h, 06000h, 06024h, 04000h, 08023h, 0F000h
            .word   0F000h, 0F000h, 02000h, 05023h, 04023h, 0601Fh, 0401Fh, 0401Fh
            .word   0F000h, 0E000h, 0501Bh, 04000h, 08017h, 0F000h, 0F000h, 0F000h
            .word   0F000h, 0F000h, 0F000h, 0F000h, 09000h, 07017h, 04015h, 07000h
            .word   04017h, 0F000h, 0D000h, 0401Fh, 0C000h, 06017h, 0D000h, 0401Ch
            .word   0F000h, 0F000h, 0D000h, 07017h, 0F000h, 04000h, 07019h, 05018h
            .word   0F000h, 03017h, 0F000h, 0F000h, 0F000h, 0F000h, 04017h, 07000h
            .word   07018h, 05000h, 0401Ch, 0F000h, 0B000h, 0E018h, 07017h, 07015h
            .word   06011h, 04010h, 0A000h, 05018h, 0A000h, 05018h, 04017h, 05015h
            .word   05000h, 07017h, 05000h, 0401Bh, 09000h, 0601Ch, 0F000h, 0F000h
            .word   09000h, 0E01Ch, 0F000h, 05000h, 07018h, 05000h, 08017h, 0F000h
            .word   0F000h, 07000h, 06017h, 0F000h, 0F000h, 0A000h, 0601Ch, 02000h
            .word   05016h, 03015h, 07000h, 06017h, 03000h, 06012h, 05013h, 0A000h
            .word   06018h, 0
Game7:      .word   4, 10, Game7A, 0
Game7A:     .word   06059h, 0401Ch, 02000h, 03020h, 03000h, 05055h, 05019h, 0C000h
            .word   05055h, 01000h, 04014h, 03014h, 02000h, 06057h, 02000h, 02015h
            .word   06000h, 02015h, 02014h, 03052h, 02000h, 02014h, 02014h, 08000h
            .word   04059h, 02000h, 0201Ch, 04000h, 04054h, 02000h, 03021h, 0E000h
            .word   03018h, 02000h, 03055h, 03000h, 02014h, 0F000h, 06055h, 02014h
            .word   02015h, 03014h, 02012h, 02000h, 04054h, 09000h, 05050h, 02010h
            .word   04000h, 04054h, 0300Eh, 04000h, 0500Dh, 0C000h, 03015h, 03000h
            .word   07054h, 0F000h, 01000h, 02014h, 02015h, 02014h, 03012h, 02000h
            .word   04054h, 03000h, 0301Ch, 08000h, 05050h, 04014h, 08000h, 03059h
            .word   0401Ah, 0A000h, 03021h, 02000h, 04020h, 0F000h, 08000h, 03020h
            .word   02020h, 0305Ch, 0201Ch, 0201Ch, 0E000h, 03018h, 02000h, 04054h
            .word   0F000h, 0F000h, 0F000h, 0C000h, 04054h, 02012h, 03000h, 02014h
            .word   0E000h, 0201Ch, 06000h, 03054h, 06000h, 02019h, 0F000h, 07000h
            .word   04054h, 09000h, 03016h, 03055h, 07000h, 02014h, 0F000h, 0F000h
            .word   02014h, 04000h, 03055h, 03000h, 02019h, 0C000h, 08055h, 03014h
            .word   03052h, 0400Eh, 0200Dh, 04000h, 03055h, 05000h, 02015h, 02014h
            .word   03052h, 03000h, 03014h, 03000h, 02018h, 04000h, 03059h, 0F000h
            .word   04000h, 08059h, 0A000h, 03015h, 03000h, 04054h, 0F000h, 03000h
            .word   03054h, 0F000h, 05000h, 03019h, 01000h, 03013h, 02012h, 02000h
            .word   04054h, 01000h, 0300Fh, 02010h, 06000h, 02015h, 0
;<<< SONGS -----------------------------------------------------------------

; Half period of each half step in microseconds; entry 0 is not used
SongHalf:   .word   0
            .word   4545, 4290, 4050, 3822, 3608, 3405, 3214, 3034
            .word   2863, 2703, 2551, 2408, 2273, 2145, 2025, 1911
            .word   1804, 1703, 1607, 1517, 1432, 1351, 1276, 1204
            .word   1136, 1073, 1012, 956, 902, 851, 804, 758
            .word   716, 676, 638, 602, 568, 536, 506, 478
            .word   451, 426
; LED of each half step. Notes outside our octave light the key with the same
; name; sharps have no key, so they light nothing.
SongLed:    .word   0
            .word   020h, 000h, 040h, 001h, 000h, 002h, 000h, 004h
            .word   008h, 000h, 010h, 000h, 020h, 000h, 040h, 001h
            .word   000h, 002h, 000h, 004h, 008h, 000h, 010h, 000h
            .word   020h, 000h, 040h, 080h, 000h, 002h, 000h, 004h
            .word   008h, 000h, 010h, 000h, 020h, 000h, 040h, 080h
            .word   000h, 002h

;------------------------------- stack and vectors -----------------------------
            .global __STACK_END
            .sect   .stack

            .sect   ".int09"                    ; Timer0_A3 CCR0
            .short  TickIsr
            .sect   ".int12"                    ; Timer1_A3 CCR1, CCR2
            .short  ToneIsr
            .sect   ".reset"
            .short  RESET
            .end
