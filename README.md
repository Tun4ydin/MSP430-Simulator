# MSP430 Simulator (G2553) — kart gerektirmez

MARS tarzı masaüstü simülatör: assembly yaz → Assemble (F3) → Run (F5) / Step (F7). Saf Python + Tkinter, harici bağımlılık yok.

## Hızlı Başlangıç

En kolay yol — tek komutla çalıştırın (Tkinter destekli Python otomatik algılanır):

```bash
./run.sh                                    # veya: python3 run.py
```

### Diğer Kullanım Seçenekleri

```bash
python3 run.py msp430sim/examples/fib.asm   # Belirtilen dosyayı açarak GUI başlatır
python3 run.py msp430sim/examples/ceng329_instrument   # Proje klasörü (çok dosyalı CCS projesi)
python3 run.py --cli msp430sim/examples/fib.asm # GUI olmadan terminalde simüle eder
python3 run.py --assemble msp430sim/examples/fib.asm # Yalnızca derler ve blokları listeler

# Paket olarak kurmak isterseniz:
pip install -e .
msp430sim                                   # Global komut

# Testleri çalıştırmak için:
python3 -m unittest discover -s tests
```

## Neler var
- MSP430 (non-X) komut seti, tüm adresleme modları, constant generator, gerçek cycle sayımı, kesmeler, LPM.
- G2553 çevre birimleri: P1/P2 (LED/buton, kenar kesmesi), Timer_A0 (stop/up/continuous/up-down, CCR0/CCR1/CCR2/TAIV), WDT (reset ve interval), UART (UCA0, TX/RX + kesmeler).
- 3D kart görünümü (F9 / "3D Kart"): MSP-EXP430G2ET LaunchPad'in TI tasarım dosyalarından (SLAR153) üretilmiş gerçek ölçülü modeli. LED'ler (D1 yeşil = P1.0, D2 kırmızı = P1.6, D3 RGB = P2.1/P2.3/P2.5), header pinleri ve DIP bacakları lojik seviyeye göre renklenir, J101 TXD/RXD jumper'ları UART trafiğinde yanıp söner. S1 (P1.3) ve S2 (RESET) model üzerinde tıklanabilir; sürükle = döndür, sağ tık = kaydır, tekerlek = yakınlaş. Saf Tkinter, ek bağımlılık yok.
- GUI: editör, listing + breakpoint (Execute sekmesinde çift tık), register/flag/cycle paneli, bellek görüntüleyici, I/O paneli (P1.3 = S1 butonu), UART konsolu, hata listesi (çift tık satıra gider).

## CENG 329 enstrüman (breadboard simülasyonu)
`Ornekler → ceng329_instrument (proje)` veya `Dosya → Proje klasoru ac...` ile CCS projesinin klasörünü açın
(örn. `329proje/firmware`). Klasördeki tüm `.asm` dosyaları birlikte assemble edilir; `SR_SER`, `BUZ_A`, `FN_REC`...
sembolleri tanımlıysa enstrüman devresi otomatik bağlanır ve 3D kart (F9) breadboard ile açılır. F5 ile çalıştırın.
- Breadboard: 8 nota tuşu (Do–Do') + REC/PLAY, 8 LED, durum LED'i, 74HC595, iki buzzer, NPN sürücüler, dirençler ve
  LaunchPad header pinlerinden gelen jumper kablolar. Tuşlara tıklayın veya klavyeden çalın: **A S D F G H J K** = Do..Do',
  **R** = REC, **P** = PLAY (1 s basılı = oyun), **0** = görünümü sıfırla.
- Model (`instrument.py`): 74HC595 P2OUT yazmalarından çözülür (SRCLK/RCLK yükselen kenarı); buzzer frekansı
  timer çıkış biriminden (TA1.1 → P2.1, TA0.1 → P2.6, P2SEL ile) ve MCLK'den hesaplanır.
- **Canlı ses** (`audio.py`): iki buzzer'ın kare dalgası, manyetik buzzer rezonansı (~2.4 kHz) ile; faz sürekli, 3 ms rampa.
  `sounddevice` + `numpy` kuruluysa ~20 ms gecikme, yoksa `ffplay` (FFmpeg) borusu, o da yoksa sessiz. Duraklatınca susar.
- Hız: varsayılan **Gerçek zaman (MCLK)**. Program DCO'yu fabrika kalibrasyonuyla (CALBC1_8MHZ/CALDCO_8MHZ ...) 1/8/12/16 MHz'e
  ayarlarsa simülasyon o frekansta gerçek zamanlı koşar; süre ve buzzer frekansı da buna göre hesaplanır.

## Sözdizimi
`label:`, `;` veya `//` yorum, `MOV.B #1, &P1OUT`, emulated komutlar (NOP RET POP BR CLR INC DEC TST INV RLA ADC SBC EINT DINT ...).
Direktifler: `.org .word .byte .ascii .asciz .space .align .equ`, TI/CCS projeleri için `.include` (aynı dosya bir kez),
`.bss ad, boyut[, hizalama]` (RAM 0x0200'den sırayla), `.sect ".intNN"`/`".reset"`, `.end`; `.cdecls .def .global .ref .retain` yok sayılır. `msp430g2553.h` sembolleri hazır (`P1OUT`, `WDTCTL`, `TASSEL_2`, `RESET_VECTOR`, `__STACK_END` ...).
Reset vektörü: `.org RESET_VECTOR` + `.word start` (yazılmazsa `start`/`main` etiketi kullanılır).
`WDTCTL = WDTPW|WDTHOLD` yazmazsanız gerçek donanımdaki gibi ~32768 cycle sonra reset olur.

## Sınırlar
ADC10, comparator, flash controller, SPI/I²C ve capture yok. Timer1_A var; timer çıkış birimi dalga biçimi olarak modellenir
(up modunda toggle ve PWM: `TimerA.output()`), pin seviyesi olarak değil. BCS cycle sayımını değiştirmez; `clock_hz()` yalnızca
gerçek zaman hızı ve süre/frekans hesabı içindir.
Kalibrasyon sabitleri `cpu.py` başında: `ACLK_DIV` (ACLK≈12 kHz), `UART_BITS`. Flash'a yazma yok sayılır (uyarı verir). Reset, RAM'deki `.org 0x0200` verisini geri yükler.
