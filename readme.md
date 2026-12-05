# vm1-decoder

This is a decoder for Panasonic SD-Voice `.VM1` files that use the **ADPCM2** codec. That is the format of Panasonic's SD-card IC voice recorders from the mid-2000s, such as the RR-XR320/330 and RR-US007/009/520/620. Nothing open source plays these files: ffmpeg, SoX, libsndfile and vgmstream have no decoder for ADPCM2, and Panasonic's own players run only on old Windows.

The decoder uses Panasonic's own step table and arithmetic. Both were read from the codec library in Panasonic's Voice Editing software; that library was never run.

![Spectrogram of 7.5 seconds of a decoded memo: stacked harmonics between 400 and 1,300 Hz gliding with the speaker's intonation](media/spectrogram.png)

This spectrogram shows 7.5 seconds of a decoded memo. The stacked, gliding lines are the harmonics of a speaking voice.

## The backstory

A few voice memos recorded on a Panasonic SD Voice recorder in March 2004 survived in my archive, and for twenty years nothing could play them. In 2026 I asked Claude, Anthropic's AI model, to try. There was no spec and no open decoder. Claude first worked out the file layout from the memos themselves and fitted an approximate codec. Then it found the codec library on the Voice Editing 2.0 install discs, which are preserved on the Internet Archive. It read the library's tables and code without running it, and replaced every fitted constant with Panasonic's. I'm sharing the result in case anyone else has `MOB001.VM1` files waiting on an old SD card.

## Using it

The decoder is a single Python 3 file with no dependencies. Writing anything other than WAV also needs [ffmpeg](https://ffmpeg.org) on the path.

```
python3 vm1.py MOB001.VM1 MOB001.wav     # 16-bit mono WAV at the recorder's rate (6,400 Hz in LP mode)
python3 vm1.py MOB001.VM1 MOB001.m4a     # any other extension goes through ffmpeg, resampled to 16 kHz
python3 vm1.py --info MOB00*.VM1         # codec, mode, length, and the block-continuity check described below
python3 vm1.py --info SD_VOICE.TKM       # the recorder's track list: start time, length and size of each memo
```

`vm1.py` can also be imported: `vm1.decode(data)` returns the samples as a list of integers.

The decoder refuses files whose codec is not ADPCM2. VM1 files can also carry TRC or G.726, which are different codecs. It also refuses ADPCM2 files in a mode other than LP, because only LP files have been seen.

## Sample files

`samples/` holds two real ADPCM2 files from March 2004:

- `MOB001-first-6s.VM1`: the file header and the first 20 blocks of a longer memo (6.4 seconds), copied byte for byte.
- `MOB002.VM1`: a complete 7.6-second memo, unchanged.

The PVC files in the [ffmpeg sample archive](https://samples.ffmpeg.org/A-codecs/pvc/) are TRC, not ADPCM2, so these may be the only public ADPCM2 samples. Anyone writing another decoder is welcome to use them.

## How the format works

### File header

The first 512 bytes are a header, and the audio follows in 512-byte blocks.

| Offset | Bytes | Meaning |
|---|---|---|
| `0x00` | `02 00` | constant |
| `0x02` | `Panasonic SD Voice` | magic, zero-padded |
| `0x1A` | `ADPCM2` | codec name, zero-padded (`TRC` in other files) |
| `0x22` | `01 00` | mode, little-endian; 1 is LP, 6,400 Hz |
| rest | zeros | |

### Audio blocks

Each 512-byte block (the last one may be short) holds:

| Byte | Meaning |
|---|---|
| 0 | step index at the start of the block, 0–90 |
| 1 | high byte of the predicted sample at the start of the block, signed |
| 2–511 | 2-bit codes, four per byte, most-significant pair first: 2,040 samples per block |

Each block is decoded on its own, starting from its header. The predictor starts at `byte1 × 256 + 128`, because the low byte is not stored. Each code then makes one sample. Bit 1 is the sign and bit 0 the size:

```
step  = STEP[index]                         STEP[i] = round(16 × 1.08^i), i = 0..90 (16 ... 16302)
diff  = step // 2 + (step if large else 0)  small code: step/2, large code: 3·step/2, in integers
pred  = pred - diff if negative else pred + diff,   clamped to -32768..32767
index = index + 3 if large else index - 2,          clamped to 0..90
```

There is no leak in the predictor, so the reload at every block is what keeps it from drifting.

### Where these facts come from

Panasonic's codec library, `ADPCM_DLL.dll` from Voice Editing 2.0, implements a family of codecs: 2- to 8-bit ADPCM2, 4-bit ADPCM1, G.726 at 2 to 5 bits, and PCM. The ADPCM2 variants share one decode routine driven by per-method tables. For "2bit ADPCM2" (internal method 13), the tables give 2 bits per code, sign mask `0x02`, index steps −2 and +3, an index limit of 90, and the step table above. The decode routine adds the step for each set magnitude bit, halving it each time, then adds the final half step. It clamps the result to 16 bits and applies nothing else.

The VM1 container is not in that library, and these parts were worked out from the files:

- **Bit order.** Read most-significant pair first, the predictor at the end of a block lands within one unit of the next header's predictor byte in 72–75 % of blocks. Read the other way round, it does so in 2 %, about chance.
- **Per-block reload.** Decoding straight through the block headers, the predictor drifts a median of about 7,000 units (out of 32,768) away from them, because nothing pulls it back. Reloading from each header keeps it in step, as with IMA ADPCM in WAV files.
- **6,400 Hz.** At 2,040 samples per block, the decoded lengths match the lengths in the recorder's track list for every file.

### Index files

Besides the `MOB00n.VM1` files, the recorder writes two index files:

- `SD_VOICE.TKM` holds one 1,024-byte record per track, big-endian, starting with `M4`. It stores the track number at `+0x02`, the length in milliseconds at `+0x0C` (whole seconds), the VM1 file size at `+0x40`, and the start time as BCD at `+0x51` (`20 04 03 22 18 06` is 2004-03-22 18:06). No titles are stored.
- `SD_VOICE.PLM` is the play list. It holds the list name, the track count, the total length in milliseconds and a cluster map.

## Open questions

1. **Headers don't always continue the index walk.** Walking a block's codes from its header index lands exactly on the next header's index in 57–68 % of blocks. The misses are mostly multiples of 5, which means one or more codes per block count as large in the file but not in the recorder's own walk. It is not clamping, nor a header sampled a few codes off the boundary; both were tested. The recorder's encoder is firmware, not in the PC library, so its rule is unknown. Because every block restarts from its header, a miss affects at most one block (0.32 s). `python3 vm1.py --info` prints this continuity score for any file.
2. **The predictor's low byte at block start** is not stored. The decoder starts in the middle of the 256-wide range, which is off by at most 128 out of 32,768.
3. **Only LP mode has been seen.** SP (8 kHz) and HQ files may differ in the mode word, the sample rate or the bits per code. The library also has 3- to 8-bit ADPCM2 methods, which this decoder does not implement.

## Limits

- Six memos from one recorder, all in LP mode, are the only real files this was tested on.
- The audio sounds like a 2-bit, 6,400 Hz phone-band recording, which is what it is.
- The tests in `tests/` do two things. They decode the two samples and check the output against hashes recorded from this version. They also encode synthetic tones with a small encoder and check that the decoder reproduces the encoder's output exactly. Run them with `python3 -m unittest discover tests`.

## Sources

- Panasonic Voice Editing Ver. 2.0 Premium Edition install discs, [preserved on the Internet Archive](https://archive.org/details/PanasonicVoiceEditing2). The codec library `ADPCM_DLL.dll` is inside the InstallShield cabinets on the first disc; it was read, not run, and is not redistributed here.
- ArchiveTeam file-format wiki, [Panasonic VM1](http://fileformats.archiveteam.org/wiki/Panasonic_VM1): magic bytes and the ADPCM2 name.
- MultimediaWiki, [Panasonic SD Voice](https://wiki.multimedia.cx/index.php/Panasonic_SD_Voice): which recorders use which codec.
- Panasonic's [Voice Editing editions](https://av.jpn.support.panasonic.com/support/global/cs/soft/connect/ve_edition.html) page and the [Voice Editing Ver. 2.0 manual](https://www.manualslib.com/manual/504733/Panasonic-Voice-Editing-Ver-2-0.html): ADPCM2 is the IC-recorder codec, with LP, SP and HQ modes.

## Credits

Claude, by Anthropic, reverse-engineered the format and wrote the decoder in 2026. Thanks to whoever preserved the Voice Editing discs on the Internet Archive.

## License

Public domain (The Unlicense). See `LICENSE`.
