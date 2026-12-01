# Listens for the wake phrase ("Ultron power on") with Windows' built-in, offline speech recognition.
# Prints READY once listening, then WAKE every time the phrase is heard. Started by ultron_launcher.py.
param([string]$Phrase = "Ultron power on", [double]$MinConfidence = 0.6)
$ErrorActionPreference = "Stop"
Add-Type -AssemblyName System.Speech
try { $rec = New-Object System.Speech.Recognition.SpeechRecognitionEngine([System.Globalization.CultureInfo]::GetCultureInfo("en-US")) }
catch { $rec = New-Object System.Speech.Recognition.SpeechRecognitionEngine }
$choices = New-Object System.Speech.Recognition.Choices
$choices.Add($Phrase)
$gb = New-Object System.Speech.Recognition.GrammarBuilder($choices)
$gb.Culture = $rec.RecognizerInfo.Culture
$wake = New-Object System.Speech.Recognition.Grammar($gb)
$wake.Name = "wake"
$rec.LoadGrammar($wake)
# Everything else people say lands in free dictation, so ordinary talk isn't mistaken for the phrase.
try { $dict = New-Object System.Speech.Recognition.DictationGrammar; $dict.Name = "other"; $rec.LoadGrammar($dict) } catch {}
$rec.SetInputToDefaultAudioDevice()
[Console]::Out.WriteLine("READY"); [Console]::Out.Flush()
while ($true) {
  $r = $rec.Recognize([TimeSpan]::FromSeconds(30))
  if ($r -and $r.Grammar.Name -eq "wake" -and $r.Confidence -ge $MinConfidence) {
    [Console]::Out.WriteLine("WAKE " + [math]::Round($r.Confidence, 2)); [Console]::Out.Flush()
  }
}
