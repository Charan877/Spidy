# SPIDY Voice — Windows Task Scheduler Registration Script
# NOTE: Windows Auto-Startup is DISABLED by default.
# SPIDY should only run when explicitly launched by the user.
# Use remove_startup_task.ps1 to verify or unregister auto-startup.

$service = New-Object -ComObject("Schedule.Service")
$service.Connect()
$rootFolder = $service.GetFolder("\")
$taskDefinition = $service.NewTask(0)

# Task Info
$regInfo = $taskDefinition.RegistrationInfo
$regInfo.Description = "SPIDY Autonomous Desktop Intelligence & Voice Assistant"
$regInfo.Author = "SPIDY"

# Settings
$settings = $taskDefinition.Settings
$settings.DisallowStartIfOnBatteries = $false
$settings.StopIfGoingOnBatteries = $false
$settings.ExecutionTimeLimit = "PT0S"
$settings.MultipleInstances = 2 # 2 = TASK_INSTANCES_IGNORE_NEW

# Trigger: User Logon
$trigger = $taskDefinition.Triggers.Create(9) # TASK_TRIGGER_LOGON
$trigger.UserId = "$env:USERDOMAIN\$env:USERNAME"

# Action: Execute pythonw.exe startup_launcher.py silently
$action = $taskDefinition.Actions.Create(0) # TASK_ACTION_EXEC
$action.Path = "D:\AI_Coding_Agent\SPIDY_VOICE\.venv\Scripts\pythonw.exe"
$action.Arguments = "D:\AI_Coding_Agent\SPIDY_VOICE\startup_launcher.py"
$action.WorkingDirectory = "D:\AI_Coding_Agent\SPIDY_VOICE"

# Register Task (6 = TASK_CREATE_OR_UPDATE, 3 = TASK_LOGON_INTERACTIVE_TOKEN)
$registeredTask = $rootFolder.RegisterTaskDefinition("SPIDY_VOICE_STARTUP", $taskDefinition, 6, $null, $null, 3)
Write-Output "Successfully registered scheduled task: $($registeredTask.Name) [State: $($registeredTask.State)]"
