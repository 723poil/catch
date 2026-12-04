const releases = "https://github.com/723poil/catch/releases";
const formerReleases = "https://github.com/723poil/maeng-mate/releases";
const fallbackVersion = "1.0.0";
const sparkleNamespace = "http://www.andymatuschak.org/xml-namespaces/sparkle";

/** 릴리스 작업에서 생성하는 Apple Silicon 설치 파일의 주소를 만든다. */
function dmgUrl(version, source = releases) {
  return `${source}/download/v${version}/Catch-${version}-macOS-arm64.dmg`;
}

/** 모든 다운로드 버튼과 릴리스 노트가 같은 버전을 가리키게 한다. */
function showRelease(version) {
  for (const link of document.querySelectorAll("[data-release-download]")) link.href = dmgUrl(version);
  for (const label of document.querySelectorAll("[data-release-label]")) label.textContent = `v${version} DMG 다운로드`;
  for (const link of document.querySelectorAll("[data-release-notes]")) link.href = `${releases}/tag/v${version}`;
}

/** 공개 피드에서 사이트가 지원하는 버전과 정확한 설치 파일을 함께 확인한다. */
async function refreshDownloadLinks() {
  showRelease(fallbackVersion);
  try {
    const response = await fetch("/latest-appcast.xml", { credentials: "omit" });
    if (!response.ok) return;
    const feed = new DOMParser().parseFromString(await response.text(), "application/xml");
    const item = feed.querySelector("rss > channel > item");
    const version = item?.getElementsByTagNameNS(sparkleNamespace, "version")[0]?.textContent?.trim();
    if (!version || !/^[1-9]\d*\.(0|[1-9]\d*)\.(0|[1-9]\d*)$/.test(version)) return;
    const enclosure = item.querySelector("enclosure")?.getAttribute("url");
    // 저장소 이름 변경 전 피드도 같은 버전의 같은 설치 파일만 허용한다.
    if (enclosure === dmgUrl(version) || enclosure === dmgUrl(version, formerReleases)) {
      showRelease(version);
    }
  } catch {
    // 피드가 없거나 연결할 수 없으면 기본 릴리스의 설치 주소를 유지한다.
  }
}

refreshDownloadLinks();
