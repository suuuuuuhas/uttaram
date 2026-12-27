// Passes microphone sound on to the page. Runs in the browser's own audio thread.
class Capture extends AudioWorkletProcessor {
  process(inputs) {
    const sound = inputs[0]?.[0];
    if (sound) this.port.postMessage(sound.slice(0));
    return true;
  }
}
registerProcessor("capture", Capture);
