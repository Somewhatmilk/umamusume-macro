; ==========================================================
; macro_helper.ahk (FULLY COMPLIANT WITH AUTOHOTKEY v2.0)
; ==========================================================
; This version converts all legacy commands to their modern v2 function equivalents.
#Requires AutoHotkey v2.0
#SingleInstance Force

global commandFile := A_ScriptDir "\command.txt"

; Set coordinate mode using v2 function syntax
CoordMode("Mouse", "Screen")


Loop {
    if (FileExist(commandFile)) {
        line := Trim(FileRead(commandFile))
        Try {
            FileDelete(commandFile)
        } Catch as e {
            ; Log the error or just ignore it and continue
        }
        
        if (line) {
            ProcessCommand(StrSplit(line, ","))
        }
    }
    Sleep 50
}

ProcessCommand(params) {
    command := params[1]

    if (command = "click") {
        targetX := Integer(params[2])
        targetY := Integer(params[3])

        origX := MouseGetPos(&origY)
        
        BlockInput("On")

        MouseMove(targetX, targetY, 0)
        Click() 
        
        if (IsNumber(origX) && IsNumber(origY)) {
             MouseMove(origX, origY, 0) 
        }

        BlockInput("Off") 
    }
    else if (command = "type") {
        if (params.Length < 2) {
            return
        }
        text_to_type := params[2]
        
        BlockInput("On") 
        Send(text_to_type) 
        BlockInput("Off") 
    }
    else if (command = "exit") {
        ExitApp()
    }
}