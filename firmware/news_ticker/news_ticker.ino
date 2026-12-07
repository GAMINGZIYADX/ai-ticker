// News ticker display for a 16x2 I2C LCD (PCF8574 @ 0x27).
//
// Serial protocol, 9600 baud, '\n'-terminated lines:
//   PC -> Uno   "M<text>"  set the message to show (max 150 chars)
//               "P"        ping
//   Uno -> PC   "READY"    sent once at boot
//               "OK"       after each M command, "PONG" after P
//               "DONE"     after a message's last page + pause + "Next in 3-2-1"
//
// The message is word-wrapped across both rows and shown one 2-line "page" at
// a time, each held for a time based on how much text it holds. Nothing
// slides, so the slow pixel response of blue LCDs doesn't smear it.
//
// Timing is millis()-driven so Serial is drained on every loop pass:
// the Uno's RX buffer is only 64 bytes and headlines are longer than that.

#include <Wire.h>
#include <hd44780.h>                       // "hd44780" library by Bill Perry
#include <hd44780ioClass/hd44780_I2Cexp.h> // auto-detects the backpack's pin mapping

hd44780_I2Cexp lcd(0x27);

const uint8_t MAX_MSG = 150;

// ---- Tuning: tweak, then re-upload ----
// A page stays up for PAGE_BASE_MS + PAGE_PER_CHAR_MS per character on it,
// Currently a flat 3.5 s per page; set PAGE_PER_CHAR_MS > 0 to give
// fuller pages more time than short ones.
const unsigned long PAGE_BASE_MS = 3500;
const unsigned long PAGE_PER_CHAR_MS = 0;
// After the last page: hold it for END_PAUSE_MS, then count down
// "Next in 3", "2", "1" (COUNTDOWN_STEP_MS each) before the next headline.
const unsigned long END_PAUSE_MS = 2000;
const uint8_t COUNTDOWN_FROM = 3;        // single digit, 1-9
const unsigned long COUNTDOWN_STEP_MS = 1000;

char rx[MAX_MSG + 2];
uint8_t rxLen = 0;

char msg[MAX_MSG + 1] = "AI News Ticker waiting for news";
uint8_t msgLen = 31;

// PAGES: showing the headline. PAUSE: holding its last page.
// COUNTDOWN: "Next in N". WAITING: DONE sent, waiting for the PC's next message.
enum Phase : uint8_t { PAGES, PAUSE, COUNTDOWN, WAITING };
Phase phase = PAGES;

const unsigned long WAIT_FALLBACK_MS = 1500; // no PC answer to DONE: replay this message

uint8_t pageEnd = 0;            // index just past the last char on screen
unsigned long phaseAt = 0;      // millis() when the current page/phase started
unsigned long holdMs = 0;       // how long the current page/phase lasts
uint8_t count = 0;              // countdown digit on screen

// Writes a full 16-char row (padded with spaces): never lcd.clear(), so no flicker.
void drawRow(uint8_t row, const char *src, uint8_t len) {
  char buf[17];
  for (uint8_t i = 0; i < 16; i++) buf[i] = (i < len) ? src[i] : ' ';
  buf[16] = '\0';
  lcd.setCursor(0, row);
  lcd.print(buf);
}

void enterPhase(Phase p, unsigned long ms) {
  phase = p;
  holdMs = ms;
  phaseAt = millis();
}

uint8_t skipSpaces(uint8_t i) {
  while (i < msgLen && msg[i] == ' ') i++;
  return i;
}

// Length of the line starting at `start`: as many whole words as fit in 16
// chars. A single word longer than 16 chars is split.
uint8_t lineLength(uint8_t start) {
  uint8_t remaining = msgLen - start;
  if (remaining <= 16) return remaining;
  for (uint8_t i = 16; i > 0; i--) {
    if (msg[start + i] == ' ') return i;  // msg[start .. start+i-1] fits
  }
  return 16;
}

void showPage(uint8_t start) {
  uint8_t l1 = skipSpaces(start);
  uint8_t len1 = lineLength(l1);
  uint8_t l2 = skipSpaces(l1 + len1);
  uint8_t len2 = lineLength(l2);

  drawRow(0, msg + l1, len1);
  drawRow(1, msg + l2, len2);

  pageEnd = l2 + len2;
  enterPhase(PAGES, PAGE_BASE_MS + PAGE_PER_CHAR_MS * (len1 + len2));
}

// "   Next in N", row 1 blank. Only the digit changes between steps.
void drawCountdown(uint8_t n) {
  char line[] = "   Next in 0";
  line[11] = '0' + n;
  drawRow(0, line, sizeof(line) - 1);
  drawRow(1, "", 0);
}

void handleLine() {
  rx[rxLen] = '\0';
  if (rxLen == 0) return;
  char cmd = rx[0];
  const char *arg = rx + 1;
  uint8_t argLen = rxLen - 1;

  if (cmd == 'M') {
    if (argLen > MAX_MSG) argLen = MAX_MSG;
    memcpy(msg, arg, argLen);
    msg[argLen] = '\0';
    msgLen = argLen;
    showPage(0);
    Serial.println(F("OK"));
  } else if (cmd == 'P') {
    Serial.println(F("PONG"));
  }
}

void readSerial() {
  while (Serial.available()) {
    char c = Serial.read();
    if (c == '\r') continue;
    if (c == '\n') {
      handleLine();
      rxLen = 0;
    } else if (rxLen < MAX_MSG + 1) {
      rx[rxLen++] = c;
    } // else: line too long, drop the overflow until '\n'
  }
}

void updatePages() {
  if (millis() - phaseAt < holdMs) return;

  switch (phase) {
    case PAGES: {
      uint8_t next = skipSpaces(pageEnd);
      if (next < msgLen) showPage(next);
      else enterPhase(PAUSE, END_PAUSE_MS);  // last page stays up a bit longer
      break;
    }
    case PAUSE:
      count = COUNTDOWN_FROM;
      drawCountdown(count);
      enterPhase(COUNTDOWN, COUNTDOWN_STEP_MS);
      break;
    case COUNTDOWN:
      if (--count > 0) {
        drawCountdown(count);
        enterPhase(COUNTDOWN, COUNTDOWN_STEP_MS);
      } else {
        Serial.println(F("DONE"));  // PC answers with the next headline
        enterPhase(WAITING, WAIT_FALLBACK_MS);
      }
      break;
    case WAITING:
      showPage(0);  // no PC connected: replay this message
      break;
  }
}

void setup() {
  Serial.begin(9600);
  lcd.begin(16, 2);
  lcd.backlight();
  showPage(0);
  Serial.println(F("READY"));
}

void loop() {
  readSerial();
  updatePages();
}
