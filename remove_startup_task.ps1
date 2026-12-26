# SPIDY Voice — Windows Task Scheduler Unregistration Script
# Permanently removes SPIDY_VOICE_STARTUP so nothing runs automatically at Windows boot.

$taskName = "SPIDY_VOICE_STARTUP"

try {
    $existingTask = Get-ScheduledTask -TaskName $taskName -ErrorAction SilentlyContinue
    if ($existingTask) {
        Unregister-ScheduledTask -TaskName $taskName -Confirm:$false
        Write-Output "Successfully removed scheduled task: $taskName"
    } else {
        Write-Output "Task $taskName does not exist in Task Scheduler (already clean)."
    }
} catch {
    Write-Warning "Could not unregister scheduled task: $_"
}
