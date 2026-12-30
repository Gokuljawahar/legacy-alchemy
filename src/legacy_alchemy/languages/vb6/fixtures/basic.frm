VERSION 5.00
Begin VB.Form frmMain
   Caption = "Main"
   Begin VB.CommandButton cmdOK
      Caption = "OK"
   End
End
Attribute VB_Name = "frmMain"
Option Explicit

Private Sub Form_Load()
    Call InitControls
    modUtils.LogMessage "loaded"
    DoWork
    x = Compute(3)
    If IsOk(x) Then
        obj.Child.Run 5
    End If
End Sub

Public Function ComputeTotal(ByVal qty As Long) As Double
    ComputeTotal = qty * 10.5
End Function

Public Property Get Ready() As Boolean
    Ready = True
End Property

Private Sub cmdOK_Click()
    With rs
        .Fields.Append "a"
    End With
    RaiseEvent Changed(1)
End Sub
