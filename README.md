# 원신 수집품 자동 마킹

수집품을 얻은 뒤 **단축키 한 번**. 게임 화면에서 위치를 찾아, 획득한 수집품을 **공식 티바트 지도와 원신맵스(게임닷)** 중 선택한 지도에 표시합니다.

[Windows 사전 배포판 v0.2.0-rc26](https://github.com/ssapgosu12/genshin-collect-marker/releases/tag/v0.2.0-rc26) · [원신맵스](https://gamedot.org/genshin/map/teyvat) · [공식 티바트 지도](https://act.hoyolab.com/ys/app/interactive-map/index.html?lang=ko-kr)

<table>
<tr>
<td width="72%"><img src="docs/images/intro-game.png" alt="수집 직후의 실제 원신 전체 게임 화면" width="680"></td>
<td valign="middle"><strong>수집하고, 누르세요.</strong><br><br>플레이 중 수집 신호를 보내면 프로그램이 지도에서 위치를 찾습니다.</td>
</tr>
<tr>
<td align="center"><img src="docs/images/intro-minimap.png" alt="위 게임 화면에서 확대한 미니맵" width="360"></td>
<td valign="middle"><strong>미니맵에서 위치를 찾습니다.</strong><br><br>워프 포인트, 거점, 고도 화살표와 지하 표기가 함께 보이는 화면도 지형과 비교합니다.</td>
</tr>
<tr>
<td align="center"><img src="docs/images/intro-result.png" alt="등록 완료 알림에 표시되는 실제 공식 지도 위치 썸네일" width="480"></td>
<td valign="middle"><strong>등록된 위치를 확인하세요.</strong><br><br>수집품 종류, 거리, 인근 지역과 공식 지도 썸네일을 완료 배너에 표시합니다.</td>
</tr>
</table>

<details>
<summary>How to install</summary>

</details>

## 작동 방식

### 1. 수집품을 얻고 단축키를 누릅니다

`0`, `-`, `=` 중 수집품에 맞는 키를 누르면 게임 화면을 캡처합니다. 미니맵이 보이는 플레이 화면과 플레이어 표시가 보이는 큰 지도에서 사용할 수 있습니다.

### 2. 파란 배너 — 캡처 완료

<img src="docs/images/banner-saved.png" alt="파란색 상자 캡처됨 배너" width="460">

화면이 저장됐습니다. 저장한 순간의 화면을 기준으로 위치 인식을 시작합니다.

### 3. 주황 배너 — 위치 인식 완료

<img src="docs/images/banner-located.png" alt="주황색 위치 인식됨·등록 확인 중 배너" width="460">

인식된 위치 주변에서 같은 종류의 미획득 수집품을 찾습니다. 지정한 거리 안의 후보 하나를 고르고 선택한 지도에서 저장 결과를 확인합니다.

### 4. 초록 배너 — 등록 완료

<img src="docs/images/banner-registered.png" alt="초록색 등록 완료 배너" width="660">

선택한 지도에서 획득 표시가 저장된 것을 확인한 뒤 완료 배너를 띄웁니다. `상자(선령)`, `신의 눈(달)`처럼 세부 종류와 위치를 함께 보여줍니다.

### 5. 공식 지도에 마킹된 위치를 확인합니다

<img src="docs/images/intro-result.png" alt="등록된 수집품을 중심에 표시한 공식 지도 썸네일" width="480">

썸네일의 가운데 체크 핀이 등록된 수집품입니다. 메인 창의 **지도 열기**로 공식 지도를 열어 획득 표시를 확인할 수도 있습니다.

### 단축키 3개 + Ctrl

| 기본 키 | 수집품 | 표시 예시 |
|---|---|---|
| `0` | 신의 눈 | 신의 눈(불), 신의 눈(물), 신의 눈(달) |
| `-` | 상자·퍼즐·도전 보상 | 상자(선령), 상자(진귀), 상자(타임어택) |
| `=` | 기타 수집품 | 기타(모라상자), 기타(음반), 기타(전망 포인트) |

신의 눈은 속성을 구분하고, 노드크라이는 **달**로 표시합니다. 기타에는 지역별 모라상자, 음반(빛나는 결정), 전망 포인트, 서적·레시피와 공식 지도의 중요 아이템 분류 중 신의 눈을 제외한 수집품이 포함됩니다.

**Ctrl과 함께 누르면 해당 종류의 가장 최근 등록을 하나 삭제합니다.** `Ctrl+0`은 최근 신의 눈, `Ctrl+-`는 최근 상자, `Ctrl+=`는 최근 기타 수집품의 획득 표시를 해제합니다. 다시 누르면 그 이전 등록으로 거슬러 갑니다. 설정에서 키를 바꾸면 Ctrl 조합도 함께 바뀝니다.

## 어려운 화면의 인식 사례

지형 위에 표시가 겹친 화면에서도 남아 있는 지형과 길을 비교합니다. 원본 화면을 먼저 인식하고, 실패하면 지도 표식을 보정한 화면으로 다시 시도합니다.

- **많은 아이콘** — 활성·비활성 워프 포인트, 신상, 거점, 퀘스트 표시, 사용자 핀 등.
- **아이콘 변형** — 본체 위·아래의 고도 화살표, 지하·층 표시, 거점의 색상 변화, 마커 위의 수락 대기 말풍선.
- **범위 표시** — 노란색·파란색 영역과 실선·점선 테두리.
- **복잡한 지형** — 건물이 밀집한 도시, 여러 길과 층이 겹쳐 보이는 지하, 밝기와 지도 배율이 달라지는 화면.

아래는 **실제 등록 성공 기록에서 고른 6가지 사례**입니다. 왼쪽은 당시 미니맵, 오른쪽은 등록된 위치의 썸네일입니다. 소개 화면의 예시는 이 6건과 별개입니다.

<table>
<thead><tr><th width="50%">캡처한 미니맵</th><th width="50%">인식 후 등록된 위치</th></tr></thead>
<tbody>
<tr>
<td align="center"><strong>01 · 지상 — 푸른 호박 호수</strong><br><br><img src="docs/images/surface-minimap.png" alt="파란색 범위와 여러 표식이 겹친 지상 미니맵" width="320"></td>
<td align="center"><img src="docs/images/surface-result.png" alt="푸른 호박 호수의 신의 눈 등록 위치" width="360"><br><br>파란색 범위와 퀘스트·사용자 표식이 지형 위에 함께 보이는 화면.</td>
</tr>
<tr>
<td align="center"><strong>02 · 도시 — 나샤 마을</strong><br><br><img src="docs/images/city-nasha-minimap.png" alt="건물과 상점 아이콘이 밀집한 나샤 마을 미니맵" width="320"></td>
<td align="center"><img src="docs/images/city-nasha-result.png" alt="나샤 마을 상자의 등록 위치" width="360"><br><br>좁은 골목, 촘촘한 건물과 상점·시설 아이콘이 함께 있는 구역.</td>
</tr>
<tr>
<td align="center"><strong>03 · 도시 — 교통 허브</strong><br><br><img src="docs/images/city-valley-minimap.png" alt="눈송이형 표식과 여러 고도·층 표시가 있는 교통 허브 미니맵" width="320"></td>
<td align="center"><img src="docs/images/city-valley-result.png" alt="교통 허브 수집품의 등록 위치" width="360"><br><br>건물·다리 위에서 퀘스트 표식과 여러 고도·층 부착 표시가 겹치는 화면.</td>
</tr>
<tr>
<td align="center"><strong>04 · 지하 — 활성 표식과 층 표시 밀집</strong><br><br><img src="docs/images/underground-icons-minimap.png" alt="여러 활성 표식과 층 표시가 밀집한 지하 미니맵" width="320"></td>
<td align="center"><img src="docs/images/underground-icons-result.png" alt="여러 아이콘이 있던 지하 구역의 등록 위치" width="360"><br><br>여러 활성 표식, 사용자 핀과 고도·층 부착 표시가 좁은 미니맵에 함께 보이는 구역.</td>
</tr>
<tr>
<td align="center"><strong>05 · 지하 — 노란 임무 범위</strong><br><br><img src="docs/images/underground-quest-minimap.png" alt="노란 임무 범위와 세 개의 부착 표식이 겹친 지하 미니맵" width="320"></td>
<td align="center"><img src="docs/images/underground-quest-result.png" alt="노란 임무 범위가 있던 지하 수집품의 등록 위치" width="360"><br><br>큰 노란 임무 범위에 사용자 핀과 워프 표식, 고도·층 표시가 함께 겹치는 화면.</td>
</tr>
<tr>
<td align="center"><strong>06 · 지하 — 활성·비활성 표식과 고도 표시</strong><br><br><img src="docs/images/underground-floor-minimap.png" alt="노란 범위와고도 표시가 있는 다른 지하층 미니맵" width="320"></td>
<td align="center"><img src="docs/images/underground-floor-result.png" alt="다른 지하 구역 상자의 등록 위치" width="360"><br><br>활성·비활성 표식이 함께 보이고 각 본체에 고도 화살표와 층 표기가 붙어 있는 구역.</td>
</tr>
</tbody>
</table>

## 등록할 지도와 시작점 선택

설정에서 사용할 지도에 로그인한 뒤 등록처를 ON으로 켜세요. 변경 즉시 저장됩니다. 기타 수집품은 공식 지도에서만 지원합니다.

| 설정 | 기본값 | 동작 |
|---|---|---|
| 상자 위치 탐색 | 양쪽 활용 | 두 지도의 위치를 참고합니다. 실제 등록은 ON인 지도에만 합니다. |
| 시작점도 인식 | 꺼짐 | 켜면 시작점에서 해당 핀을 따로 등록할 수 있습니다. |
| 보상에 연결된 시작점 함께 마킹 | 켜짐 | 상자를 열고 등록할 때 연결이 확인된 선령·도전 시작점도 등록합니다. 끄면 시작점을 따로 등록해야 합니다. |

**시작점 ↔ 보상 동기화**는 켜진 지도별로 빠진 핀만 추가합니다. 여러 상자가 공유하는 시작점 하나만으로 각 상자를 완료 처리하지 않습니다. 두 사이트 사이에서 기록을 옮길 때는 화살표를 사용하세요. 합치기는 추가만 하고, 단방향 덮어쓰기는 기존 표시를 해제할 수 있습니다. 먼저 비교 목록을 확인하세요.

핀 대조표의 **시작점 검토**에서 사진과 설명으로 추정한 도착지, 참고 위치, 자동 등록 제외 사유를 볼 수 있습니다. 남은 수집품 화면의 원석은 상자 보상 추정치입니다.

## 메인 화면과 부가기능

<img src="docs/images/main-window.png" alt="현재 UI의 기본 단축키, 거리 제한, 지도 열기와 미등록 큐 구성도" width="900">

- **거리 제한** — 가까운 미획득 수집품 한 개만 고릅니다. 기본값은 수평 약 20m입니다.
- **중복 마킹 안내** — 가까운 미획득 상자가 없을 때 `max(거리 제한×50%, 5m)` 안의 기존 마킹을 확인합니다. 프로그램의 등록 완료 기록도 있으면 **이미 마킹되었습니다**, 공식 지도 표시만 확인되면 **이미 마킹되었을수 있습니다**를 안내합니다.
- **미인식·미등록 큐** — 실패한 캡처를 남기고 선택·전체 재시도, 보관, 삭제와 미리보기를 제공합니다.
- **알림·소리 설정** — 단축키, 캡처 대기시간, 배너 유지·페이드, 캡처 효과음과 캐릭터 음성·볼륨을 조절합니다. 등록 완료 배너는 설정한 유지·페이드 시간의 1.5배로 표시합니다.
- **HDR·화면 설정** — HDR 캡처와 흰색 역보정, 인식용 밝기 조절, 키보드·패드 UI를 지원합니다.
- **지도 업데이트** — 공식 지도 기반 지형 데이터와 수집품 목록을 갱신합니다. 일반 모드에서는 앱 시작 시 등록용 브라우저와 목록을 미리 준비합니다.
- **버전·패치노트** — 메인 창에서 현재 버전과 변경 내용을 확인합니다.

저사양 모드는 전체 지도만 인식하며 등록용 브라우저를 미리 열지 않습니다.

## Disclaimer

- **위치를 인식하지 못하거나 다른 수집품에 잘못 마킹할 수 있습니다.** 화면의 밝기·배율·가림, 지도 개방 상태와 데이터 차이가 결과에 영향을 줍니다. 완료 썸네일을 확인하고 잘못 등록되면 해당 종류의 Ctrl 단축키로 해제하세요.
- 사례 6건은 선정된 성공 예시이며 전체 환경의 성공률을 뜻하지 않습니다. 위치 썸네일은 실제 성공 기록의 좌표·등록 대상으로 다시 생성했습니다. 배너와 메인 창 그림은 현재 UI를 설명하는 구성도이며 실제 데스크톱 촬영 화면은 아닙니다. 소개 게임 화면은 전체 구도를 유지하고 UID와 여행자 닉네임을 검정 박스로 가렸습니다.
- 지상·지하는 구분하지만 지하의 세부 층 번호 일치를 강제하지 않습니다. 지하 미리보기 이미지가 없으면 지상 지도 기준 위치로 안내합니다. 게임 내 실제 수집품과 공식 지도 핀의 묶음 단위가 다를 수 있습니다.
- Windows 11 x64와 Google Chrome이 필요하며 등록할 지도에 로그인해야 합니다. 프로그램은 화면을 캡처하며 게임 메모리를 읽지 않습니다.
- 자체 발급 인증서로 서명했습니다. Windows에서 미신뢰 인증서나 SmartScreen 경고가 나타날 수 있고, 다른 PC의 백신 오탐 방지를 보장하지 않습니다.
- `capture-settings.json`, `captures/`, `official-browser-profile/`에는 개인 설정·캡처·로그인 상태가 들어갑니다. 다른 사람에게 전달하지 마세요. 업데이트할 때는 앱을 종료한 뒤 이 폴더와 설정을 옮기면 기록을 유지할 수 있습니다. 큐의 **삭제**는 캡처 삭제이며 공식 지도 획득 표시 해제는 **Ctrl+수집 키**입니다.
- 소스는 **GPL-3.0**입니다. 위치 인식기는 [Jude-Chaer/genshin-overlay](https://github.com/Jude-Chaer/genshin-overlay)의 `63ba3eaf0e1ae008e35294ab217824c4dc6d1407`을 기반으로 합니다. 네이티브 라이브러리 고지는 `THIRD_PARTY_LICENSES/`, 음원별 출처는 `sounds/manifest.json`을 참고하세요.
- 원신, 지도·스크린샷과 캐릭터 음성의 권리는 HoYoverse 및 각 권리자에게 있습니다. 이 자산들은 프로그램 코드의 GPL로 재허락되지 않습니다. **본 도구는 HoYoverse의 공식 제품이 아닙니다.**

- 원신맵스 자료는 [게임닷 플레이위키 기여자](https://gamedot.org/genshin/map/teyvat)의 [CC BY-NC-SA 2.0 KR](https://creativecommons.org/licenses/by-nc-sa/2.0/kr/)에 따라 출처를 표시하며, 좌표 대응과 보상 추정을 위해 가공했습니다.
