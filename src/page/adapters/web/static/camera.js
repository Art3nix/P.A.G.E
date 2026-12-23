// Takes photos with the camera. They go to P.A.G.E's own server, which looks at them and keeps none.

const WIDTH = 640;

export class Camera {
  // `video` shows the picture while it is on the page.
  constructor(video = document.createElement("video")) {
    this.video = video;
    this.video.muted = true;
    this.video.playsInline = true;
  }

  async start() {
    if (!navigator.mediaDevices) {
      throw new Error("The browser allows the camera only on this machine or over https.");
    }
    this.stream = await navigator.mediaDevices.getUserMedia({
      video: { width: { ideal: WIDTH }, facingMode: "user" },
    });
    this.video.srcObject = this.stream;
    await this.video.play();
  }

  // Returns a JPEG, or null if the camera gives no picture.
  async photo() {
    const { videoWidth, videoHeight } = this.video;
    if (!videoWidth) return null;
    const canvas = document.createElement("canvas");
    canvas.width = Math.min(WIDTH, videoWidth);
    canvas.height = Math.round((canvas.width * videoHeight) / videoWidth);
    canvas.getContext("2d").drawImage(this.video, 0, 0, canvas.width, canvas.height);
    return new Promise((resolve) => canvas.toBlob(resolve, "image/jpeg", 0.8));
  }

  stop() {
    this.stream?.getTracks().forEach((track) => track.stop());
    this.video.srcObject = null;
    this.stream = undefined;
  }
}
