grammar T;
s : e ID EOF ;
e : ';' | {true}? ;
ID : [a-z]+ ;
WS : [ \t\r\n]+ -> skip ;
