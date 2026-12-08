// News ticker display for a 16x2 I2C LCD (PCF8574 @ 0x27).
//
// Serial protocol, 9600 baud, '\n'-terminated lines:
//   PC -> Uno   "M<text>"  set the message to show (max 150 chars)
//               "P"        ping
//               "S<page_ms>,<page_per_char_ms>,<end_pause_ms>,<countdown_from>,<countdown_step_ms>"
//                          timing (the PC sends it from config.json on connect)
//   Uno -> PC   "READY"    sent once at boot
//               "OK"       after each M/S command, "PONG" after P
//               "DONE"     after a message's last page + pause + "Next in 3-2-1"
//
// LCD Studio (the PC app's designer streams its animation frame by frame):
//   PC -> Uno   "F<32 bytes>"   raw frame, row 0 then row 1. Bytes 0x10-0x17 show
//                               custom glyph 0-7, 0x20-0xFF the LCD's ROM characters.
//               "G<n><16 hex>"  custom glyph n (0-7): 8 rows, 2 hex digits each (5 low bits)
//               "B0" / "B1"     backlight off / on
//   Uno -> PC   "OK" after each. F/G/B pause the news pages until the next "M".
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

// ---- Timing ----
// Defaults used until the PC sends "S..." (values from %APPDATA%\AITicker\config.json).
// A page stays up for pageBaseMs + pagePerCharMs per character on it.
// After the last page: hold it for endPauseMs, then count down
// "Next in 3", "2", "1" (countdownStepMs each) before the next headline.
unsigned long pageBaseMs = 3500;
unsigned long pagePerCharMs = 0;
unsigned long endPauseMs = 2000;
uint8_t countdownFrom = 3;               // single digit, 1-9
unsigned long countdownStepMs = 1000;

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

// LCD Studio: while `studio` is set the news pages are paused and the PC draws.
bool studio = false;
uint8_t shown[32];              // what studio mode last wrote to each cell
bool shownValid = false;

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
  enterPhase(PAGES, pageBaseMs + pagePerCharMs * (len1 + len2));
}

// "   Next in N", row 1 blank. Only the digit changes between steps.
void drawCountdown(uint8_t n) {
  char line[] = "   Next in 0";
  line[11] = '0' + n;
  drawRow(0, line, sizeof(line) - 1);
  drawRow(1, "", 0);
}

// LCD Studio frame: writes only the cells that changed since the last frame.
void drawFrame(const uint8_t *cells, uint8_t len) {
  for (uint8_t row = 0; row < 2; row++) {
    bool inRun = false;  // the LCD's address counter already points at this cell
    for (uint8_t col = 0; col < 16; col++) {
      uint8_t i = row * 16 + col;
      uint8_t c = (i < len) ? cells[i] : ' ';
      if (c >= 0x10 && c <= 0x17) c -= 0x10;  // custom glyph 0-7
      else if (c < 0x20) c = ' ';
      if (shownValid && shown[i] == c) {
        inRun = false;
        continue;
      }
      if (!inRun) {
        lcd.setCursor(col, row);  // also leaves CGRAM after a createChar()
        inRun = true;
      }
      lcd.write(c);
      shown[i] = c;
    }
  }
  shownValid = true;
}

int8_t hexNibble(char c) {
  if (c >= '0' && c <= '9') return c - '0';
  if (c >= 'A' && c <= 'F') return c - 'A' + 10;
  if (c >= 'a' && c <= 'f') return c - 'a' + 10;
  return -1;
}

// "G3" + 16 hex digits: false (no OK) if malformed.
bool defineGlyph(const char *arg, uint8_t argLen) {
  if (argLen != 17 || arg[0] < '0' || arg[0] > '7') return false;
  uint8_t rows[8];
  for (uint8_t r = 0; r < 8; r++) {
    int8_t hi = hexNibble(arg[1 + 2 * r]);
    int8_t lo = hexNibble(arg[2 + 2 * r]);
    if (hi < 0 || lo < 0) return false;
    rows[r] = ((hi << 4) | lo) & 0x1F;
  }
  lcd.createChar(arg[0] - '0', rows);
  return true;
}

void handleLine() {
  rx[rxLen] = '\0';
  if (rxLen == 0) return;
  char cmd = rx[0];
  const char *arg = rx + 1;
  uint8_t argLen = rxLen - 1;

  if (cmd == 'F' || cmd == 'G' || cmd == 'B') {
    if (cmd == 'F') {
      drawFrame((const uint8_t *)arg, argLen);
    } else if (cmd == 'G') {
      if (!defineGlyph(arg, argLen)) return;
    } else {
      if (arg[0] == '0') lcd.noBacklight();
      else lcd.backlight();
    }
    studio = true;
    Serial.println(F("OK"));
    return;
  }

  if (cmd == 'M') {
    if (studio) {  // back to the news from the LCD Studio
      studio = false;
      shownValid = false;
      lcd.backlight();
    }
    if (argLen > MAX_MSG) argLen = MAX_MSG;
    memcpy(msg, arg, argLen);
    msg[argLen] = '\0';
    msgLen = argLen;
    showPage(0);
    Serial.println(F("OK"));
  } else if (cmd == 'P') {
    Serial.println(F("PONG"));
  } else if (cmd == 'S') {
    // "S3500,0,2000,3,1000"; a malformed line leaves the timing unchanged
    unsigned long v[5];
    char *p = (char *)arg;
    for (uint8_t i = 0; i < 5; i++) {
      char *end;
      v[i] = strtoul(p, &end, 10);
      if (end == p) return;  // missing number: no OK, PC keeps going
      p = (*end == ',') ? end + 1 : end;
    }
    if (v[3] < 1 || v[3] > 9) return;
    pageBaseMs = v[0];
    pagePerCharMs = v[1];
    endPauseMs = v[2];
    countdownFrom = (uint8_t)v[3];
    countdownStepMs = v[4];
    Serial.println(F("OK"));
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
      else enterPhase(PAUSE, endPauseMs);  // last page stays up a bit longer
      break;
    }
    case PAUSE:
      count = countdownFrom;
      drawCountdown(count);
      enterPhase(COUNTDOWN, countdownStepMs);
      break;
    case COUNTDOWN:
      if (--count > 0) {
        drawCountdown(count);
        enterPhase(COUNTDOWN, countdownStepMs);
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
  if (!studio) updatePages();
}
