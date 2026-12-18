/* Read the text aloud with Microsoft Edge's online neural voices. */
#pragma once
#include "common.h"

bool tts_speak(const WCHAR *text); /* false when the edge folder is missing, or cannot start */
void tts_stop(void);
bool tts_busy(void);   /* still synthesizing or speaking: the panel's timer asks */
bool tts_failed(void); /* the last utterance failed (network, voice, ...) */
void tts_release(void); /* the helper is leaving */
