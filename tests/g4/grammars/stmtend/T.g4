grammar T;
prog : stmt* EOF ;
stmt : ID '=' ID eos | 'x' eos eos ;
eos : ';' | EOF | {true}? ;
ID : [a-z]+ ;
COMMENT : '//' ~[\n]* -> channel(HIDDEN) ;
WS : [ \t\r\n]+ -> skip ;
