# Android端末でBluetoothオーディオ接続中でも、本体スピーカーのメディア音量を変更

## 困りごと

外出時にスマートフォンの本体スピーカーから突然音が出ないよう、Taskerで「自宅のWi-Fiが切れたらメディア音量を0にする」というプロファイルを使っていた。  
しかしTaskerの「メディア音量」アクションは、その時点で音が出ている出力先（アクティブな機器）の音量を変えるため、Bluetoothオーディオで音楽を聴いている最中に発動すると、Bluetooth側の音量が0になってしまう。  
欲しいのは「Bluetoothオーディオ側には一切触らず、本体スピーカー側の音量だけを0にする」方法である。

## 結論

Androidの音響サービス `IAudioService` には、**出力先を指定してその音量（保持値）を書き換える**ためのメソッド `setDeviceVolume` が存在する。これをroot権限で標準コマンド `service call` から直接呼び出すことで、Bluetooth接続中でもスピーカー側の音量だけを変更できた。端末側に常駐プログラムやモジュールは不要で、コマンド単体で動作する。

検証した端末（POCO F7 Ultra / HyperOS 4.0 / Android 17）でのコマンドは以下の通り。スピーカーのメディア音量を0にする。

```
service call audio 17 i32 1 i32 1 i32 3 i32 0 i32 0 i32 0 i32 0 i32 150 i32 1 i32 0 i32 2 s16 "" s16 "" i32 2 i32 0 i32 0 s16 android
```

実測結果：Bluetooth接続中（Bluetooth側の音量100、再生先はBluetooth）にこのコマンドを実行すると、スピーカー側の保持値だけが84→0に変わり、Bluetooth側は不変だった。その後Bluetoothを切断してもスピーカー音量は0のままだった。

また、本体スピーカーで音楽再生中（スピーカーがアクティブな状態）に実行した場合も、その場でミュートになることを確認した（自宅Wi-Fi切断をトリガーにした運用での実測）。Bluetooth未接続のまま外出した場合でもスピーカーが確実に無音になるため、用途上は好ましい挙動である。

## なぜ設定キーの書き換えではダメだったか

Androidはメディア音量を出力先ごとに保持しており、その値はシステム設定にも記録される（`volume_music_speaker`、`volume_music_bt_a2dp` など。`dumpsys audio` の `STREAM_MUSIC: Current:` 行で確認できる）。

では設定キーを直接書けばよいかというと、実測では**効かなかった**。

- スピーカーがアクティブな状態で `settings put system volume_music_speaker 75` と書いても、実際の音量（AudioServiceの保持値）は変わらない
- Bluetooth接続中（スピーカーは非アクティブ）に設定キーを0と書いてからBluetoothを切断しても、スピーカー音量は保持値（89）のままだった

つまり設定キーは「AudioServiceが起動時に読み、変更時に書き出す保存場所」にすぎず、動作中のAudioServiceはメモリ上の保持値を絶対とする。保持値を書き換えるには、AudioServiceへの正規の指示経路を通す必要がある。

## setDeviceVolumeについて

`IAudioService.setDeviceVolume(VolumeInfo, AudioDeviceAttributes, String callingPackage)` は、指定した機器の音量保持値を設定するBinderメソッドである。AOSPの実装では、

- 対象が現在アクティブな機器の場合は何もしない（no-op）
- 非アクティブな機器に対しては、その機器の保持値を書き換える

という動作をする。「アクティブでない側だけを変えたい」という今回の用途にそのまま合致する。

ただし検証機（POCO F7 Ultra / HyperOS 4.0）では、対象がアクティブな場合も実際に音量が変更された（前述の実測）。AOSPの記述とは異なる挙動であり、ベンダー側の実装差異か、アクティブ判定の条件の違いによるものと考えられる。機種・ビルドによって挙動が変わる可能性がある点に注意。

なお、このメソッドには権限チェック（MODIFY_AUDIO_ROUTING系）が付いている。root（uid 0）からの呼び出しで通ることを実機で確認した。通常のadb shell（uid 2000）で通るかは未検証。

## 引数の内訳

`service call audio 17` の `17` は、このビルドのIAudioServiceにおける `setDeviceVolume` のトランザクションコード。以降の引数は、AIDLのプロキシが送信するパーセルを `service call` の引数形式（`i32` = 32ビット整数、`s16` = 文字列）で写したものである。

| 値 | 意味 |
|---|---|
| `i32 1` | VolumeInfoがnullでないことを示すマーカー |
| `i32 1` | VolumeInfo.mUsesStreamType = true |
| `i32 3` | VolumeInfo.mStreamType = 3（STREAM_MUSIC） |
| `i32 0` | VolumeInfo.mHasMuteState = false |
| `i32 0` | VolumeInfo.mIsMuted = false |
| `i32 0` | **VolumeInfo.mVolIndex = 目標の音量**（ここを変える） |
| `i32 0` | VolumeInfo.mMinVolIndex = 0 |
| `i32 150` | VolumeInfo.mMaxVolIndex = 150（この機種のSTREAM_MUSIC最大値。`dumpsys audio` で確認） |
| `i32 1` | AudioDeviceAttributesがnullでないことを示すマーカー |
| `i32 0` | AudioDeviceAttributes.mRole = 0（ROLE_OUTPUT） |
| `i32 2` | AudioDeviceAttributes.mType = 2（TYPE_BUILTIN_SPEAKER） |
| `s16 ""` | AudioDeviceAttributes.mAddress = "" |
| `s16 ""` | AudioDeviceAttributes.mName = "" |
| `i32 2` | AudioDeviceAttributes.mNativeType = 2（DEVICE_OUT_SPEAKER） |
| `i32 0` | AudioDeviceAttributes.mAudioProfiles = 空 |
| `i32 0` | AudioDeviceAttributes.mAudioDescriptors = 空 |
| `s16 android` | callingPackage |

## 値の算出方法（解析手順）

トランザクションコードやパーセルの並びは、設定ファイルや実行時に問い合わせできる一覧としては存在しない。端末のフレームワークそのものを解析して読み取る必要がある。手順は以下の通りで、すべて読み取りのみの操作である。

1. 端末から `/system/framework/framework.jar` を取得する（root権限のSSHやadb pullなど）
2. dex解析ツール（androguardなど）で `android.media.IAudioService$Stub` を開き、定数フィールド `TRANSACTION_setDeviceVolume` の値を読む（このビルドでは17）
3. `IAudioService$Stub$Proxy.setDeviceVolume` の命令列から、送信順序（インターフェーストークン → VolumeInfo → AudioDeviceAttributes → 文字列）を確認する
4. `VolumeInfo.writeToParcel` と `AudioDeviceAttributes.writeToParcel` の命令列から、各クラスが「どの項目を、どの順番で、どの型で」書くかを読み取る
5. `AudioDeviceAttributes` のコンストラクタを追い、派生して決まる値（mNativeTypeなど）を確認する
6. 送信データがすべて整数と文字列だけで構成されていれば、`service call` の引数でそのまま表現できる

この手順を自動化したのが同梱の `gen_command.py` である。framework.jarを渡すとコマンドを生成し、項目の並びが想定と変わっていた場合は、間違ったコマンドを出力せずエラーで停止する。

```
pip install androguard
python3 gen_command.py framework.jar 0 150
```

## 注意事項

- **root権限が必要**（呼び出し元の権限チェックを通すため）
- **トランザクションコードとパーセルの並びはOSビルド依存**である。同じ機種・同じビルドなら端末が変わっても同一だが、OSアップデートでフレームワークが変わるとずれる可能性がある。アップデート後は上記の手順で再算出し、実行前後に `dumpsys audio` で保持値を確認してから使うこと
- 実行しても音は鳴らない（音量の保持値を書き換えるだけであり、再生は行わない）

## 検証環境

- POCO F7 Ultra / HyperOS 4.0（Android 17、SDK 37）
- 実行経路：MagiskSSH経由のrootシェルから `service call` を実行
- 結果：Bluetooth接続中にスピーカーのメディア音量保持値を84→0に変更成功。Bluetooth側は不変。切断後も0を維持。スピーカー再生中（アクティブ時）にもミュートになることを確認
