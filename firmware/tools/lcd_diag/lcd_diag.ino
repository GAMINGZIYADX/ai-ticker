// LCD diagnostic: blinks the backlight every second, fills row 1 with solid
// blocks and row 2 with "0123456789ABCDEF". Reports I2C ACK over serial.
#include <Wire.h>
#include <LiquidCrystal_I2C.h>

LiquidCrystal_I2C lcd(0x27, 16, 2);

void setup() {
  Serial.begin(9600);
  Wire.begin();
  lcd.init();
  lcd.setCursor(0, 0);
  for (uint8_t i = 0; i < 16; i++) lcd.write((uint8_t)0xFF);
  lcd.setCursor(0, 1);
  lcd.print("0123456789ABCDEF");
}

void loop() {
  static bool on = false;
  on = !on;
  if (on) lcd.backlight(); else lcd.noBacklight();
  Wire.beginTransmission(0x27);
  byte err = Wire.endTransmission();
  Serial.print(F("backlight="));
  Serial.print(on ? F("ON ") : F("OFF"));
  Serial.print(F(" i2c_ack="));
  Serial.println(err == 0 ? F("yes") : F("NO"));
  delay(1000);
}
