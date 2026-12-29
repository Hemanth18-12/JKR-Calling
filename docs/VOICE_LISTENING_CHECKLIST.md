# Offline speech checks

The shared formatter and both streaming clients expand valid ISO calendar dates and rupee amounts with up to two fractional digits. English sentences in mixed profiles retain English units. The voice model reads the digits. The chunker waits for the next character after a digit followed by a period so it can distinguish a decimal from the end of a sentence.

- Sarvam Bulbul v3 uses the base language for normalization. Keep the original code-mixed words and pass the matching base code. [Language](https://docs.sarvam.ai/api/api-guides-tutorials/text-to-speech/how-to/set-the-language) · [Pace](https://docs.sarvam.ai/api/api-guides-tutorials/text-to-speech/how-to/adjust-the-speed)
- Cartesia Sonic 3.6 supports Telugu, Hindi and English with the respective base language codes. [Model reference](https://docs.cartesia.ai/build-with-cartesia/tts-models/latest)
- OpenAI PCM fallback uses 24 kHz signed 16-bit little-endian samples. The voices are optimized for English. [Speech guide](https://developers.openai.com/api/docs/guides/text-to-speech)

## Local audio

FFmpeg measured a synthetic one-second 440 Hz signal before and after conversion to telephone audio. The 24 kHz source measured −21.1 dB mean and −18.1 dB peak. The 8 kHz mono μ-law output measured −21.0 dB mean and −18.1 dB peak. The five local macOS speech samples were also converted and measured separately. The original AIFF and phone WAV files are in the sibling `JKR-voice-samples` folder on the development machine.

| Profile | Source mean / peak (dBFS) | Phone mean / peak (dBFS) |
| --- | --- | --- |
| Telugu | −16.6 / −4.6 | −16.6 / −4.8 |
| Telugu-English | −16.8 / −4.3 | −16.8 / −4.4 |
| Hindi | −18.2 / −1.5 | −18.3 / −1.7 |
| Hindi-English | −18.4 / −1.5 | −18.4 / −1.7 |
| English | −17.1 / −1.2 | −17.1 / −1.4 |

All five phone samples retained peak headroom. The environment could generate files but lacked audio input for listening. Human review is pending.

```sh
ffmpeg -f lavfi -i sine=frequency=440:sample_rate=24000:duration=1 tone.wav
ffmpeg -i tone.wav -ar 8000 -ac 1 -c:a pcm_mulaw phone.wav
ffmpeg -i phone.wav -af volumedetect -f null -
```

## Human review

For a local comparison on macOS, use the installed voices below. The examples describe a fictional fee and date. Repeat the listening checks on authorized provider samples when available.

```sh
say -v Geeta -o te.aiff "మీ అపాయింట్‌మెంట్ 5 జనవరి 2027, ఉదయం 10 గంటలకు. రుసుము 1250 రూపాయలు మరియు 50 పైసలు."
say -v Geeta -o te-en.aiff "మీ appointment 5 జనవరి 2027, ఉదయం 10 గంటలకు. Consultation fee 1250 రూపాయలు మరియు 50 పైసలు అండి."
say -v Lekha -o hi.aiff "आपकी मुलाक़ात 5 जनवरी 2027 को सुबह 10 बजे है। शुल्क 1250 रुपये और 50 पैसे है।"
say -v Lekha -o hi-en.aiff "आपकी appointment 5 जनवरी 2027 को सुबह 10 बजे है। Consultation fee 1250 रुपये और 50 पैसे है।"
say -v Rishi -o en.aiff "Your appointment is on 5 January 2027 at 10 AM. The fee is 1250 rupees and 50 paise."
```

1. Listen to each original and its 8 kHz mono μ-law conversion at the same playback volume.
2. Write down the amount, date and time by ear. Check for a pause inside the amount, swapped day and month, or a missing morning cue.
3. Check articulation of business names, English terms in mixed sentences and the transition back to Telugu or Hindi. Listen for natural pauses before questions.
4. Compare short answers with longer sentences. Note clipped endings, distortion, distracting volume shifts and any words lost when the caller interrupts.
