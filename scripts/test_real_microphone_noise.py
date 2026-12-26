"""
Test real physical hardware microphone capture against our updated VAD and spectral discriminator.
"""
import os
import sys

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)

import sounddevice as sd
import numpy as np
import audio_capture
import time

def evaluate_real_mic():
    print("[real_mic_test] Initializing hardware microphone capture...", flush=True)
    sr = 16000
    duration_s = 2.0
    frames = int(sr * duration_s)

    try:
        data = sd.rec(frames, samplerate=sr, channels=1, dtype="int16")
        sd.wait()
        data_1d = data.squeeze()
        rms = audio_capture.calculate_rms(data_1d)
        spec = audio_capture.analyze_chunk_spectrum(data_1d, sr)

        print(f"[real_mic_test] Captured {duration_s}s of live room acoustic data:")
        print(f"  • RMS Energy:          {rms:.6f}")
        print(f"  • Is Speech-Like:      {spec['is_speech_like']}")
        print(f"  • Spectral Flatness:   {spec['spectral_flatness']:.4f}")
        print(f"  • Harmonicity:         {spec['harmonicity']:.4f}")
        print(f"  • Voice Band Ratio:    {spec['voice_band_ratio']:.4f}")
        print(f"  • Low Rumble Ratio:    {spec['rumble_ratio']:.4f}")
        print(f"  • High Freq Ratio:     {spec['high_ratio']:.4f}")
        print(f"  • Zero-Crossing Rate:  {spec['zcr']:.4f}")

        # Test chunk-by-chunk VAD simulation
        chunk_size = 800  # 50ms
        num_chunks = len(data_1d) // chunk_size
        candidate_count = 0
        confirmed_count = 0
        mgr = audio_capture.AudioCaptureManager(sample_rate=sr)
        mgr.ambient_rms = max(0.001, rms)

        for i in range(num_chunks):
            chunk = data_1d[i*chunk_size : (i+1)*chunk_size]
            c_rms = audio_capture.calculate_rms(chunk)
            c_spec = audio_capture.analyze_chunk_spectrum(chunk, sr)
            snr_db = 20.0 * np.log10((c_rms + 1e-9) / (mgr.ambient_rms + 1e-9)) if mgr.ambient_rms > 0 else 0.0
            eff_thresh = max(0.012, min(0.035, max(mgr.energy_threshold, mgr.ambient_rms * 2.2)))
            is_cand = (c_rms > eff_thresh and snr_db >= 5.0 and c_spec["is_speech_like"])
            if is_cand:
                candidate_count += 1
                if candidate_count >= 4:
                    confirmed_count += 1
            else:
                candidate_count = 0

        print(f"[real_mic_test] Simulated 50ms Chunk Processing ({num_chunks} chunks):")
        print(f"  • False Activation Candidates: {candidate_count}")
        print(f"  • False Activations Confirmed:  {confirmed_count}")
        if confirmed_count == 0:
            print("  ✓ SUCCESS: Zero false activations on ambient room background noise!")
        else:
            print(f"  ⚠ NOTE: {confirmed_count} candidate frames detected (inspect room volume).")

        return {
            "rms": rms,
            "spec": spec,
            "confirmed_false_activations": confirmed_count,
        }
    except Exception as exc:
        print(f"[real_mic_test] Error recording from microphone: {exc}")
        return {"error": str(exc)}

if __name__ == "__main__":
    evaluate_real_mic()
